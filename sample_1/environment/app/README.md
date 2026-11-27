# ledger

A small ledger service. Accounts hold a balance in integer cents; a transfer moves
cents from one account to another.

In production several API processes run behind a load balancer, each started with
the same `--db` file:

```bash
python -m ledger.server --port 8001 --db /data/ledger.db
python -m ledger.server --port 8002 --db /data/ledger.db
```

Python 3.10+ standard library only.

## API

All bodies are JSON. Errors answer `{"error": "<message>"}`.

| Method and path | Body | Success |
|---|---|---|
| `GET /health` | | `200 {"status": "ok"}` |
| `POST /accounts` | `{"id": "alice", "balance": 1000}` | `201 {"id", "balance"}` |
| `GET /accounts/<id>` | | `200 {"id", "balance"}` |
| `POST /transfers` | `{"request_id": "...", "from": "alice", "to": "bob", "amount": 250}` | `201 {"transfer_id", "request_id", "from", "to", "amount"}` |

`request_id` is chosen by the client, one per transfer it wants to make.

Errors:

- `400`: the body is not valid JSON, or a field is missing or invalid (`amount` must be a
  positive integer, `from` and `to` must differ).
- `404`: an account does not exist.
- `409`: `POST /accounts` with an id that already exists.
- `422`: the source account cannot cover the amount.
