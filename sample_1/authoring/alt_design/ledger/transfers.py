"""Alternative design, transfers.

Differs from the reference on purpose: BEGIN EXCLUSIVE instead of IMMEDIATE, a separate
requests table holding a fingerprint of the body, a guarded conditional debit whose
rowcount decides between applying and refusing, and replies rebuilt with a join.
"""

import hashlib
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


def fingerprint(source, target, amount):
    return hashlib.sha256(f"{source}\0{target}\0{amount}".encode()).hexdigest()


def create_transfer(conn, payload):
    request_id, source, target, amount = parse_transfer(payload)
    conn.execute("BEGIN EXCLUSIVE")
    committed = False
    try:
        transfer = _apply(conn, request_id, source, target, amount)
        conn.execute("COMMIT")
        committed = True
        return transfer
    finally:
        if not committed:
            conn.execute("ROLLBACK")


def _apply(conn, request_id, source, target, amount):
    seen = conn.execute(
        "SELECT r.fingerprint, t.id, t.from_account, t.to_account, t.amount"
        " FROM requests r JOIN transfers t ON t.id = r.transfer_id WHERE r.request_id = ?",
        (request_id,),
    ).fetchone()
    if seen is not None:
        if seen["fingerprint"] != fingerprint(source, target, amount):
            raise RequestIdConflict("request_id already used for a different transfer")
        return {"transfer_id": seen["id"], "request_id": request_id, "from": seen["from_account"],
                "to": seen["to_account"], "amount": seen["amount"]}

    for account_id in (source, target):
        if conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is None:
            raise UnknownAccount(f"unknown account {account_id!r}")
    debited = conn.execute(
        "UPDATE accounts SET balance = balance - ? WHERE id = ? AND balance >= ?", (amount, source, amount)
    ).rowcount
    if debited != 1:
        raise InsufficientFunds("insufficient funds")
    conn.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))

    transfer_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO transfers (id, request_id, from_account, to_account, amount, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (transfer_id, request_id, source, target, amount, datetime.now(timezone.utc).isoformat()),
    )
    conn.execute(
        "INSERT INTO requests (request_id, fingerprint, transfer_id) VALUES (?, ?, ?)",
        (request_id, fingerprint(source, target, amount), transfer_id),
    )
    return {"transfer_id": transfer_id, "request_id": request_id, "from": source, "to": target, "amount": amount}
