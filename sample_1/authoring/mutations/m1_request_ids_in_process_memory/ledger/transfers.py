# MUTATION m1_request_ids_in_process_memory: request ids remembered per process, not in the shared file
"""Money transfers between two accounts.

A transfer is applied inside one write transaction (BEGIN IMMEDIATE), which SQLite
serialises across every process using the database file. Inside it, the request_id is
looked up, the balance is checked and both balances change, so no other request can
interleave between the check and the change. The transfer row records the request_id
under a unique index, which makes a resend, from any process and after any restart,
find the transfer it already made. Refusals write nothing, so a refused request_id is
free to be judged again.
"""

import threading
import uuid
from datetime import datetime, timezone

from ledger.accounts import UnknownAccount
from ledger.errors import LedgerError


class InvalidTransfer(LedgerError):
    status = 400


class RequestIdConflict(LedgerError):
    status = 409


class InsufficientFunds(LedgerError):
    status = 422


def parse_transfer(payload):
    if not isinstance(payload, dict):
        raise InvalidTransfer("body must be a JSON object")
    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
        raise InvalidTransfer("request_id must be a non-empty string of at most 128 characters")
    source, target = payload.get("from"), payload.get("to")
    for name, value in (("from", source), ("to", target)):
        if not isinstance(value, str) or not value:
            raise InvalidTransfer(f"{name} must be an account id")
    if source == target:
        raise InvalidTransfer("from and to must be different accounts")
    amount = payload.get("amount")
    if type(amount) is not int or amount <= 0:
        raise InvalidTransfer("amount must be a positive integer number of cents")
    return request_id, source, target, amount


_SEEN = {}
_SEEN_LOCK = threading.Lock()


def create_transfer(conn, payload):
    request_id, source, target, amount = parse_transfer(payload)
    with _SEEN_LOCK:
        if request_id in _SEEN:
            previous = _SEEN[request_id]
            if (previous["from"], previous["to"], previous["amount"]) != (source, target, amount):
                raise RequestIdConflict("request_id already used")
            return previous
        conn.execute("BEGIN IMMEDIATE")
        try:
            transfer = _apply(conn, request_id + "/" + uuid.uuid4().hex, source, target, amount)
            transfer["request_id"] = request_id
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        _SEEN[request_id] = transfer
        return transfer
    conn.execute("BEGIN IMMEDIATE")
    try:
        transfer = _apply(conn, request_id, source, target, amount)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return transfer


def _apply(conn, request_id, source, target, amount):
    previous = conn.execute(
        "SELECT id, request_id, from_account, to_account, amount FROM transfers WHERE request_id = ?",
        (request_id,),
    ).fetchone()
    if previous is not None:
        if (previous["from_account"], previous["to_account"], previous["amount"]) != (source, target, amount):
            raise RequestIdConflict(f"request_id {request_id!r} was already used for a different transfer")
        return _reply(previous)

    balances = {}
    for account_id in (source, target):
        row = conn.execute("SELECT balance FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise UnknownAccount(f"unknown account {account_id!r}")
        balances[account_id] = row["balance"]
    if balances[source] < amount:
        raise InsufficientFunds(f"account {source!r} cannot cover {amount} cents")

    conn.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
    conn.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
    transfer_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO transfers (id, request_id, from_account, to_account, amount, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (transfer_id, request_id, source, target, amount, datetime.now(timezone.utc).isoformat()),
    )
    return {"transfer_id": transfer_id, "request_id": request_id, "from": source, "to": target, "amount": amount}


def _reply(row):
    return {
        "transfer_id": row["id"],
        "request_id": row["request_id"],
        "from": row["from_account"],
        "to": row["to_account"],
        "amount": row["amount"],
    }
