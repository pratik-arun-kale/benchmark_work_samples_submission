# Authoring notes: ledger-exactly-once-transfers

## What the task is

A small ledger API (Python standard library, `http.server` + SQLite) runs as several
processes sharing one database file. Clients resend a transfer with the same `request_id`
when they are unsure it went through. The starting code ignores `request_id` and does
read-check-write in separate statements and commits. The result is that resends
double-apply, simultaneous transfers overdraw, and lost updates create or destroy money.

The agent has to make five outcomes hold across lost replies, restarts, process
choice and concurrency (see `instruction.md`).

## Why it is hard for a good reason

- **The obvious fix is per-process.** A dict of seen request ids, or a `threading.Lock`,
  passes every single-process resend and fails as soon as a resend reaches another
  process or arrives after a restart. The shared state has to be the database file.
- **Check-then-act across processes.** Looking the `request_id` up before taking the write
  lock, or reading the balance before it, passes sequential tests and fails only when
  requests truly overlap. The tests release up to 40 requests through one barrier across
  three processes.
- **Refusals are not results.** Rule 3 says a refused request is judged again later. An
  implementation that caches every reply (a common idempotency-middleware design) fails it.
- **SQLite specifics.** The default deferred transaction can't be upgraded under contention
  without `SQLITE_BUSY`, and the base has no busy timeout. Both surface as 5xx under load,
  which rule 5 forbids.
- The ticket describes outcomes and failure classes and never names a mechanism (no
  "idempotency key table", no "BEGIN IMMEDIATE", no lock type).

## Fairness decisions

- Only what the ticket pins is asserted: status codes, `transfer_id` stability, the
  `from`/`to`/`amount` fields, balances read through `GET /accounts/<id>`. Error messages,
  storage layout, response extras and `transfer_id` format are free.
- A resend after a refusal may legitimately succeed (rule 3). The mixed-traffic case
  therefore allows the two copies of one request to answer 422 and 201, and it reconciles
  balances against every `request_id` that got any 201.
- The harness starts processes **one at a time**, each answering `/health` before the next.
  First validation run: three processes started at once raced on `PRAGMA
  journal_mode=WAL`, and SQLite answers "database is locked" there without waiting. The
  ticket does not ask for simultaneous startup, so the harness must not test it.
- A cluster that fails during setup is stopped in a `finally` (found in the same run:
  orphan server processes were left behind).
- The lost-reply case hangs up right after sending, then waits up to 20s for the
  transfer to show before resending. The deadline is measured from the drop, not from the
  test start.
- HTTP timeouts are 60s per request. The fastest correct variant finishes the file in
  about a minute.

## Mutations (`authoring/mutations/`, each a full `ledger/transfers.py` over the reference)

| Mutation | Wrong design it stands for | Expected to be caught by |
|---|---|---|
| `m1_request_ids_in_process_memory` | Seen ids in a per-process dict | resend to another process, resend after restart, simultaneous copies |
| `m2_body_not_compared` | Dedup by `request_id` only | reused `request_id` → 409 (all three variants), conflicting bodies at once |
| `m3_request_id_checked_before_lock` | Lookup outside the write transaction | simultaneous copies, conflicting bodies at once, mixed traffic (race-dependent: 1–3 of these per run) |
| `m4_refusal_recorded` | Caches refusals like results | refused request judged again, refused id carries a different transfer |
| `m5_balance_read_before_lock` | Funds check on a balance read before the lock | simultaneous spending, mixed traffic |

`authoring/alt_design/` is a second correct implementation with a different structure:
`BEGIN EXCLUSIVE`, a separate `requests` table with a body fingerprint, a guarded
conditional debit, and replies rebuilt with a join. It must pass every case, which shows
the tests are not tied to the reference's internals.

## Validation

See `../../MANIFEST.md` for what was actually run and the results.

## Not done

- No agent or model runs, so difficulty is a design claim, not a measurement.
- No crash-mid-transfer fault (killing a process between the debit and the credit). The
  reference is atomic, so it would pass, but the harness has no deterministic way to stop
  a process at that point without a test hook the ticket would have to name.
