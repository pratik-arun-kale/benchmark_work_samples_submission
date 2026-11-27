"""Accounts: an id and a balance in integer cents."""

import sqlite3

from ledger.errors import LedgerError


class InvalidAccount(LedgerError):
    status = 400


class AccountExists(LedgerError):
    status = 409


class UnknownAccount(LedgerError):
    status = 404


def create_account(conn, payload):
    if not isinstance(payload, dict):
        raise InvalidAccount("body must be a JSON object")
    account_id = payload.get("id")
    balance = payload.get("balance", 0)
    if not isinstance(account_id, str) or not account_id or len(account_id) > 64:
        raise InvalidAccount("id must be a non-empty string of at most 64 characters")
    if type(balance) is not int or balance < 0:
        raise InvalidAccount("balance must be a non-negative integer number of cents")
    try:
        conn.execute("INSERT INTO accounts (id, balance) VALUES (?, ?)", (account_id, balance))
        conn.commit()
    except sqlite3.IntegrityError:
        raise AccountExists(f"account {account_id!r} already exists")
    return {"id": account_id, "balance": balance}


def get_account(conn, account_id):
    row = conn.execute("SELECT id, balance FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if row is None:
        raise UnknownAccount(f"unknown account {account_id!r}")
    return {"id": row["id"], "balance": row["balance"]}
