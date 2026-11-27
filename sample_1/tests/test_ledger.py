"""Behaviour of the ledger API when several processes share one database file.

Every case starts real server processes (`python -m ledger.server`) on a fresh, empty
database file and talks to them over HTTP, the way clients behind a load balancer do.
"""

import http.client
import json
import os
import random
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

APP_DIR = os.environ.get("LEDGER_APP_DIR", "/app")
PROCESSES = 3
START_DEADLINE = 30.0
HTTP_TIMEOUT = 60.0


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Cluster:
    """Several API processes started with the same --db file."""

    def __init__(self, workdir, size):
        self.workdir = workdir
        self.db_path = str(workdir / "ledger.db")
        self.size = size
        self.procs = []
        self.ports = []
        self.starts = 0

    def start(self):
        # One process at a time, each answering /health before the next starts.
        for _ in range(self.size):
            port = free_port()
            self.starts += 1
            log = open(self.workdir / f"server-{self.starts}.log", "wb")
            proc = subprocess.Popen(
                [sys.executable, "-m", "ledger.server", "--port", str(port), "--db", self.db_path],
                cwd=APP_DIR,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            log.close()
            self.procs.append(proc)
            self.ports.append(port)
            self._wait_ready(proc, port)

    def _wait_ready(self, proc, port):
        deadline = time.monotonic() + START_DEADLINE
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                pytest.fail(f"server on port {port} exited with {proc.returncode}:\n{self.logs()}")
            try:
                status, _ = request(port, "GET", "/health")
                if status == 200:
                    return
            except OSError:
                pass
            time.sleep(0.05)
        pytest.fail(f"server on port {port} did not answer /health within {START_DEADLINE}s")

    def stop(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in self.procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        self.procs, self.ports = [], []

    def restart(self):
        self.stop()
        self.start()

    def port(self, index):
        return self.ports[index % len(self.ports)]

    def logs(self):
        return "\n".join(path.read_text(errors="replace") for path in sorted(self.workdir.glob("server-*.log")))


def request(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=HTTP_TIMEOUT)
    try:
        data = None if body is None else json.dumps(body).encode()
        headers = {} if data is None else {"Content-Type": "application/json"}
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = raw
        return response.status, payload
    finally:
        conn.close()


def send_and_drop(port, body):
    """Send a transfer and hang up before reading the reply, as a client whose reply is lost."""
    data = json.dumps(body).encode()
    head = (
        "POST /transfers HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(data)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode()
    with socket.create_connection(("127.0.0.1", port), timeout=HTTP_TIMEOUT) as sock:
        sock.sendall(head + data)
        sock.shutdown(socket.SHUT_WR)


@pytest.fixture
def cluster(tmp_path):
    cluster = Cluster(tmp_path, PROCESSES)
    try:
        cluster.start()
        yield cluster
    finally:
        cluster.stop()


def open_account(cluster, account_id, balance):
    status, body = request(cluster.port(0), "POST", "/accounts", {"id": account_id, "balance": balance})
    assert status == 201, body


def balance_of(cluster, account_id, via=0):
    status, body = request(cluster.port(via), "GET", f"/accounts/{account_id}")
    assert status == 200, body
    return body["balance"]


def transfer(cluster, request_id, source, target, amount, via=0):
    body = {"request_id": request_id, "from": source, "to": target, "amount": amount}
    return request(cluster.port(via), "POST", "/transfers", body)


def new_id():
    return uuid.uuid4().hex


def assert_definite(status, body, cluster):
    assert status < 500, f"server answered {status} {body}\n{cluster.logs()}"


def wait_for_balance(cluster, account_id, expected, deadline=20.0):
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        if balance_of(cluster, account_id) == expected:
            return
        time.sleep(0.05)
    pytest.fail(f"{account_id} never reached {expected}; it holds {balance_of(cluster, account_id)}")


def run_together(calls, workers=None):
    """Run every call at once: all threads are released by one barrier."""
    barrier = threading.Barrier(len(calls))

    def run(call):
        barrier.wait(timeout=30)
        return call()

    with ThreadPoolExecutor(max_workers=workers or len(calls)) as pool:
        return list(pool.map(run, calls))


# --- the API as documented --------------------------------------------------


def test_a_transfer_moves_the_amount_and_answers_with_its_fields(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 50)
    rid = new_id()
    status, body = transfer(cluster, rid, "alice", "bob", 250)
    assert status == 201, body
    assert isinstance(body["transfer_id"], str) and body["transfer_id"]
    assert (body["request_id"], body["from"], body["to"], body["amount"]) == (rid, "alice", "bob", 250)
    assert balance_of(cluster, "alice", via=1) == 750
    assert balance_of(cluster, "bob", via=2) == 300


def test_transfers_with_different_request_ids_are_all_applied(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    ids = set()
    for i in range(3):
        status, body = transfer(cluster, new_id(), "alice", "bob", 100, via=i)
        assert status == 201, body
        ids.add(body["transfer_id"])
    assert len(ids) == 3
    assert balance_of(cluster, "alice") == 700
    assert balance_of(cluster, "bob") == 300


def test_a_transfer_involving_an_unknown_account_is_404_and_changes_nothing(cluster):
    open_account(cluster, "alice", 1000)
    status, _ = transfer(cluster, new_id(), "alice", "nobody", 100)
    assert status == 404
    status, _ = transfer(cluster, new_id(), "nobody", "alice", 100)
    assert status == 404
    assert balance_of(cluster, "alice") == 1000


@pytest.mark.parametrize(
    "body",
    [
        {"from": "alice", "to": "bob", "amount": 10},
        {"request_id": "", "from": "alice", "to": "bob", "amount": 10},
        {"request_id": "r", "to": "bob", "amount": 10},
        {"request_id": "r", "from": "alice", "to": "alice", "amount": 10},
        {"request_id": "r", "from": "alice", "to": "bob", "amount": 0},
        {"request_id": "r", "from": "alice", "to": "bob", "amount": -5},
        {"request_id": "r", "from": "alice", "to": "bob", "amount": 1.5},
        {"request_id": "r", "from": "alice", "to": "bob", "amount": "10"},
        {"request_id": "r", "from": "alice", "to": "bob", "amount": True},
        ["not", "an", "object"],
    ],
    ids=["no-request-id", "empty-request-id", "no-from", "same-account", "zero", "negative",
         "fraction", "string-amount", "boolean-amount", "not-an-object"],
)
def test_an_invalid_transfer_is_400_and_changes_nothing(cluster, body):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    status, _ = request(cluster.port(0), "POST", "/transfers", body)
    assert status == 400
    assert balance_of(cluster, "alice") == 1000
    assert balance_of(cluster, "bob") == 0


def test_a_transfer_the_source_cannot_cover_is_422_and_changes_nothing(cluster):
    open_account(cluster, "alice", 100)
    open_account(cluster, "bob", 0)
    status, _ = transfer(cluster, new_id(), "alice", "bob", 101)
    assert status == 422
    assert balance_of(cluster, "alice") == 100
    assert balance_of(cluster, "bob") == 0


# --- resending a request ----------------------------------------------------


def test_a_request_sent_again_to_the_same_process_moves_money_once(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    rid = new_id()
    first = transfer(cluster, rid, "alice", "bob", 300)
    second = transfer(cluster, rid, "alice", "bob", 300)
    assert first[0] == 201 and second[0] == 201, (first, second)
    assert second[1]["transfer_id"] == first[1]["transfer_id"]
    assert (second[1]["from"], second[1]["to"], second[1]["amount"]) == ("alice", "bob", 300)
    assert balance_of(cluster, "alice") == 700
    assert balance_of(cluster, "bob") == 300


def test_a_request_sent_again_to_another_process_moves_money_once(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    rid = new_id()
    replies = [transfer(cluster, rid, "alice", "bob", 300, via=i) for i in range(PROCESSES)]
    assert all(status == 201 for status, _ in replies), replies
    assert len({body["transfer_id"] for _, body in replies}) == 1
    assert balance_of(cluster, "alice") == 700
    assert balance_of(cluster, "bob") == 300


def test_a_request_whose_reply_was_lost_moves_money_once_when_sent_again(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    rid = new_id()
    send_and_drop(cluster.port(0), {"request_id": rid, "from": "alice", "to": "bob", "amount": 300})
    wait_for_balance(cluster, "bob", 300)
    status, body = transfer(cluster, rid, "alice", "bob", 300, via=1)
    assert status == 201, body
    assert (body["from"], body["to"], body["amount"]) == ("alice", "bob", 300)
    assert balance_of(cluster, "alice") == 700
    assert balance_of(cluster, "bob") == 300


def test_a_request_sent_again_after_every_process_restarted_moves_money_once(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    rid = new_id()
    status, first = transfer(cluster, rid, "alice", "bob", 300)
    assert status == 201, first
    cluster.restart()
    status, again = transfer(cluster, rid, "alice", "bob", 300, via=2)
    assert status == 201, again
    assert again["transfer_id"] == first["transfer_id"]
    assert balance_of(cluster, "alice") == 700
    assert balance_of(cluster, "bob") == 300


def test_copies_of_one_request_arriving_at_once_move_money_once(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    rid = new_id()
    calls = [lambda i=i: transfer(cluster, rid, "alice", "bob", 300, via=i) for i in range(24)]
    replies = run_together(calls)
    for status, body in replies:
        assert_definite(status, body, cluster)
        assert status == 201, body
    assert len({body["transfer_id"] for _, body in replies}) == 1
    assert balance_of(cluster, "alice") == 700
    assert balance_of(cluster, "bob") == 300


# --- reusing a request_id ---------------------------------------------------


@pytest.mark.parametrize(
    "changed",
    [("alice", "bob", 200), ("alice", "carol", 300), ("carol", "bob", 300)],
    ids=["other-amount", "other-target", "other-source"],
)
def test_a_request_id_reused_for_a_different_transfer_is_409_and_changes_nothing(cluster, changed):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    open_account(cluster, "carol", 1000)
    rid = new_id()
    status, first = transfer(cluster, rid, "alice", "bob", 300)
    assert status == 201, first
    status, body = transfer(cluster, rid, *changed, via=1)
    assert status == 409, body
    assert (balance_of(cluster, "alice"), balance_of(cluster, "bob"), balance_of(cluster, "carol")) == (700, 300, 1000)
    status, again = transfer(cluster, rid, "alice", "bob", 300, via=2)
    assert status == 201 and again["transfer_id"] == first["transfer_id"], again


def test_different_transfers_under_one_request_id_arriving_at_once_apply_only_one(cluster):
    open_account(cluster, "alice", 10_000)
    open_account(cluster, "bob", 0)
    rid = new_id()
    amounts = [100 + i for i in range(18)]
    calls = [lambda i=i, a=a: (a, transfer(cluster, rid, "alice", "bob", a, via=i)) for i, a in enumerate(amounts)]
    results = run_together(calls)
    applied = []
    for amount, (status, body) in results:
        assert_definite(status, body, cluster)
        assert status in (201, 409), body
        if status == 201:
            applied.append(amount)
    assert len(applied) == 1, applied
    assert balance_of(cluster, "alice") == 10_000 - applied[0]
    assert balance_of(cluster, "bob") == applied[0]


def test_a_refused_request_is_judged_again_when_sent_again_later(cluster):
    open_account(cluster, "alice", 100)
    open_account(cluster, "bob", 0)
    open_account(cluster, "carol", 1000)
    rid = new_id()
    status, _ = transfer(cluster, rid, "alice", "bob", 300)
    assert status == 422
    status, body = transfer(cluster, new_id(), "carol", "alice", 500, via=1)
    assert status == 201, body
    status, body = transfer(cluster, rid, "alice", "bob", 300, via=2)
    assert status == 201, body
    assert balance_of(cluster, "alice") == 300
    assert balance_of(cluster, "bob") == 300


def test_a_request_id_whose_transfer_was_refused_can_carry_a_different_transfer(cluster):
    open_account(cluster, "alice", 100)
    open_account(cluster, "bob", 0)
    rid = new_id()
    status, _ = transfer(cluster, rid, "alice", "bob", 300)
    assert status == 422
    status, body = transfer(cluster, rid, "alice", "bob", 60, via=1)
    assert status == 201, body
    assert balance_of(cluster, "alice") == 40
    assert balance_of(cluster, "bob") == 60


# --- many requests at once --------------------------------------------------


def test_transfers_arriving_at_once_never_take_an_account_below_zero(cluster):
    open_account(cluster, "alice", 1000)
    open_account(cluster, "bob", 0)
    calls = [lambda i=i: transfer(cluster, new_id(), "alice", "bob", 100, via=i) for i in range(40)]
    replies = run_together(calls)
    for status, body in replies:
        assert_definite(status, body, cluster)
        assert status in (201, 422), body
    assert sum(status == 201 for status, _ in replies) == 10
    assert balance_of(cluster, "alice") == 0
    assert balance_of(cluster, "bob") == 1000


def test_mixed_traffic_with_resends_reconciles_to_the_transfers_that_moved_money(cluster):
    accounts = {"a": 300, "b": 300, "c": 300, "d": 300}
    for account_id, balance in accounts.items():
        open_account(cluster, account_id, balance)
    rng = random.Random(20261023)
    planned = []
    for _ in range(120):
        source, target = rng.sample(sorted(accounts), 2)
        planned.append((new_id(), source, target, rng.randint(1, 150)))
    sends = [(p, via) for p in planned for via in rng.sample(range(PROCESSES), 2)]
    rng.shuffle(sends)

    def send(item):
        (rid, source, target, amount), via = item
        return item[0], transfer(cluster, rid, source, target, amount, via=via)

    with ThreadPoolExecutor(max_workers=24) as pool:
        results = list(pool.map(send, sends))

    moved = {}
    for (rid, source, target, amount), (status, body) in results:
        assert_definite(status, body, cluster)
        assert status in (201, 422), body
        if status == 201:
            assert (body["from"], body["to"], body["amount"]) == (source, target, amount)
            assert moved.setdefault(rid, body["transfer_id"]) == body["transfer_id"], rid

    expected = dict(accounts)
    for rid, source, target, amount in planned:
        if rid in moved:
            expected[source] -= amount
            expected[target] += amount
    actual = {account_id: balance_of(cluster, account_id) for account_id in accounts}
    assert actual == expected
    assert sum(actual.values()) == sum(accounts.values())
    assert min(actual.values()) >= 0
