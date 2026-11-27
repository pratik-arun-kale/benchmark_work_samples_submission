"""Money transfers between two accounts."""

import uuid
from datetime import datetime, timezone

from ledger.accounts import UnknownAccount
from ledger.errors import LedgerError


class InvalidTransfer(LedgerError):
    status = 400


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


def create_transfer(conn, payload):
    request_id, source, target, amount = parse_transfer(payload)

    source_row = conn.execute("SELECT balance FROM accounts WHERE id = ?", (source,)).fetchone()
    if source_row is None:
        raise UnknownAccount(f"unknown account {source!r}")
    target_row = conn.execute("SELECT balance FROM accounts WHERE id = ?", (target,)).fetchone()
    if target_row is None:
        raise UnknownAccount(f"unknown account {target!r}")
    if source_row["balance"] < amount:
        raise InsufficientFunds(f"account {source!r} cannot cover {amount} cents")

    conn.execute("UPDATE accounts SET balance = ? WHERE id = ?", (source_row["balance"] - amount, source))
    conn.commit()
    conn.execute("UPDATE accounts SET balance = ? WHERE id = ?", (target_row["balance"] + amount, target))
    conn.commit()

    transfer = {
        "transfer_id": uuid.uuid4().hex,
        "request_id": request_id,
        "from": source,
        "to": target,
        "amount": amount,
    }
    conn.execute(
        "INSERT INTO transfers (id, request_id, from_account, to_account, amount, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (transfer["transfer_id"], request_id, source, target, amount, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return transfer
