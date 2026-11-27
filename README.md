# Benchmark task work sample: `ledger-exactly-once-transfers`

One complete benchmark task in the [Harbor](https://github.com/laude-institute/harbor)
task format (the layout `harbor tasks init` generates: `instruction.md`, `task.toml`,
`environment/`, `tests/`, `solution/`), plus the authoring material that shows how it was
checked: mutations, a second correct design and a control runner.

**About this sample.** It was written for this application, with AI coding assistance,
so that it can be shared freely. It has not been submitted to or accepted by any
benchmark, and no AI agent has been run against it, so its difficulty has not been
measured. My earlier task-authoring work was for a private client and is covered by
confidentiality, so none of that material is included here.

## What the task evaluates

An agent gets a small ledger API (Python standard library: `http.server` and SQLite) that
runs as **several processes sharing one database file**. Clients resend a transfer with the
same `request_id` whenever they are unsure it went through. The starting code ignores
`request_id` and checks and changes balances in separate statements and commits, so
resends double-apply, simultaneous transfers overdraw, and lost updates create or destroy
money.

The ticket (`sample_1/instruction.md`) asks for five outcomes, whatever happens to
connections, processes and concurrency. It describes outcomes and never names a mechanism:

1. One `request_id` moves money at most once; every reply for it carries the same `transfer_id`.
2. A `request_id` reused for a different transfer gets `409` and changes nothing.
3. No balance goes below zero (`422`), and a refused request is judged again if sent again later.
4. Money is conserved: balances reconcile exactly with the transfers that moved money.
5. No `5xx` under any load.

## The engineering challenge

The traps are the designs that look right and pass a sequential test:

- **Per-process memory.** Seen ids in a dict or a `threading.Lock` fail once a resend
  reaches another process or arrives after a restart.
- **Check-then-act.** Looking up the `request_id`, or reading the balance, before taking the
  database write lock fails only when requests really overlap across processes.
- **Caching every reply.** Storing refusals like successes (a common idempotency-middleware
  pattern) breaks rule 3.
- **SQLite contention.** Deferred transactions and no busy timeout turn contention into
  `database is locked`, which is a 5xx.

The reference (`sample_1/solution/`) applies each transfer in one `BEGIN IMMEDIATE`
transaction with a unique index on `request_id`, conditional balance updates, and no row
written on refusal.

## What the automated tests do

`sample_1/tests/test_ledger.py` has 27 cases (pytest, stdlib HTTP client). Each case
starts three real server processes on a fresh database file and drives faults
deterministically:

- **Lost reply:** the client sends the request and hangs up before reading the reply,
  waits until the transfer shows, then resends to a different process.
- **Restart:** all processes are stopped and started again between the request and its resend.
- **Simultaneity:** up to 40 requests are released by one `threading.Barrier`, spread
  across the processes.
- **Reconciliation:** 120 seeded random transfers, each sent twice to different
  processes. Final balances must equal the starting balances plus the effect of every
  `request_id` that received a `201`.

16 cases are regression checks of the documented API and pass on the starting code. The
other 11 fail on the starting code and pass on the reference.

## Execution environment

- `sample_1/environment/Dockerfile`: `python:3.11-slim` plus `pytest==8.3.4`; the app is copied to `/app`.
- `sample_1/tests/test.sh`: runs pytest in `/app` and writes `1` or `0` to `/logs/verifier/reward.txt`.
- `sample_1/solution/solve.sh`: copies the two reference modules into `/app/ledger/`.
- Code is Python 3.10+ standard library only. The service needs no network.

## How to run it

With Harbor and Docker:

```bash
harbor run -p sample_1 -a oracle    # reference solution: expected reward 1
harbor run -p sample_1 -a nop       # starting code: expected reward 0
```

Without Docker (Python 3.10+ and pytest on the host):

```bash
cd sample_1
python authoring/run_controls.py --runs 3
```

This runs the tests against the starting code (must fail), the reference and an
alternative correct design (must pass every case on every run), and five mutations (each
must be caught). See `MANIFEST.md` for what was actually run.

## Files

```
README.md                     this file
MANIFEST.md                   what is included, provenance, validation performed, limitations
sample_1/
  instruction.md              the ticket the agent receives
  task.toml                   Harbor task configuration
  environment/Dockerfile      the agent's and verifier's image
  environment/app/            the starting service (README, ledger/*.py)
  tests/test.sh               verifier entry point
  tests/test_ledger.py        the 27 tests
  solution/solve.sh           reference solution entry point
  solution/files/ledger/      reference db.py and transfers.py
  authoring/NOTES.md          design, fairness decisions, mutations
  authoring/alt_design/       a structurally different correct implementation
  authoring/mutations/        five wrong implementations, one per expected failure mode
  authoring/run_controls.py   runs every variant and checks the expected outcome
```
