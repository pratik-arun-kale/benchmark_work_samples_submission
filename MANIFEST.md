# Manifest

## Provenance

| | |
|---|---|
| Sample | `sample_1/`: `ledger-exactly-once-transfers` |
| Source directory | None. This is a new task, written directly in this folder. It was not copied from another repository. |
| Origin | Written in October 2026 as a work sample for this application, with AI coding assistance (Claude Code), at Pratik Kale's direction. |
| Submitted or accepted anywhere | No. |
| Benchmark | Harbor task format (layout from `harbor tasks init`, Harbor CLI 0.20.0, `schema_version = "1.3"`). It is **not** a Terminal-Bench 3.0 task. Harbor is the harness Terminal-Bench uses, but this task has not been submitted to Terminal-Bench. |

## Files

| Path | Purpose |
|---|---|
| `README.md` | Overview for the reader |
| `MANIFEST.md` | This file |
| `sample_1/instruction.md` | The ticket given to the agent |
| `sample_1/task.toml` | Harbor task configuration (timeouts, metadata) |
| `sample_1/environment/Dockerfile` | `python:3.11-slim` + `pytest==8.3.4`, app copied to `/app` |
| `sample_1/environment/app/README.md` | API documentation the agent starts from |
| `sample_1/environment/app/ledger/__init__.py`, `errors.py`, `accounts.py`, `db.py`, `transfers.py`, `server.py` | The starting service (contains the defects) |
| `sample_1/tests/test.sh` | Verifier entry point; writes `/logs/verifier/reward.txt` |
| `sample_1/tests/test_ledger.py` | 27 tests (16 regression, 11 fail-to-pass) |
| `sample_1/solution/solve.sh` | Copies the reference modules into `/app/ledger/` |
| `sample_1/solution/files/ledger/db.py`, `transfers.py` | Reference solution |
| `sample_1/authoring/NOTES.md` | Design rationale, fairness decisions, mutation table |
| `sample_1/authoring/alt_design/ledger/db.py`, `transfers.py` | Second correct implementation with a different design |
| `sample_1/authoring/mutations/m1…m5/ledger/transfers.py` | Five wrong implementations (full files, applied over the reference) |
| `sample_1/authoring/run_controls.py` | Runs the tests against every variant and checks expected outcomes |

## Intentionally omitted

- **All material from earlier client work** (a private task-authoring engagement): its
  ticket, hidden tests, reference solution and evaluation results. It is confidential and
  not mine to distribute, so nothing from it was copied, renamed or paraphrased into this
  sample.
- `__pycache__/` and `.pyc` files produced by local test runs.
- Local test databases and server logs (created in temporary directories, never inside this folder).

## Security check

`grep` over every included file for API keys, tokens, passwords, private keys, email
addresses, client or employer names, and local user paths found **no matches**. The
package contains no `.env` files, credentials or binaries.

## Validation actually performed

All runs were on Windows 11, Python 3.10.0, pytest 8.3.4, with the tests talking to real
server processes over localhost.

1. **Base vs reference.** Base: 16 passed, 11 failed (exactly the 11 fail-to-pass cases).
   Reference: 27/27.
2. **Harness bugs found and fixed during validation:**
   - Starting three processes at the same moment raced on `PRAGMA journal_mode=WAL`
     ("database is locked"), which failed one reference run. The harness now starts
     processes one at a time.
   - A cluster that failed during setup left server processes running. The fixture now
     stops them in a `finally`.
   - Mutation `m3` had also dropped the body comparison, so it was partly caught by the 409
     cases. Fixed so it fails only the concurrency cases it stands for.
3. **First full control run** (`run_controls.py --runs 3`): every variant as expected. Base
   failed 11; reference 27/27 ×3; alt_design 27/27 ×3; each mutation failed at least one case.
4. **Catch reliability of the race-dependent mutations**, extra repeats: `m3` caught 5/5
   runs, `m5` caught 4/4 runs (the repeat loop was interrupted by a session restart).
   Counting the final run, that is 6/6 and 5/5.
5. **Final full control run** on the files as packaged: see the table below.
6. **ZIP check:** the archive was listed and test-extracted to a temporary folder, and the
   file list compared with this manifest.

### Final control run

`python authoring/run_controls.py --runs 3`, output `ALL CONTROLS AS EXPECTED`:

| Variant | Expected | Result |
|---|---|---|
| base (starting code) | fail | 16/27: the 11 fail-to-pass cases fail |
| reference | pass ×3 | 27/27, 27/27, 27/27 |
| alt_design | pass ×3 | 27/27, 27/27, 27/27 |
| m1_request_ids_in_process_memory | fail | 18/27 |
| m2_body_not_compared | fail | 23/27 |
| m3_request_id_checked_before_lock | fail | 26/27 (caught only by mixed traffic this run) |
| m4_refusal_recorded | fail | 25/27 |
| m5_balance_read_before_lock | fail | 25/27 |

`m3` depends on a race. In earlier runs it failed 2–3 cases; in this run it failed one.
It was caught on every run observed (6 of 6), but the margin varies. A stronger test (more
simultaneous copies, or more resends in the mixed case) would widen it.

## Not run, and why

| Check | Why not |
|---|---|
| `docker build` of `environment/` | Docker was uninstalled from this machine during the session, so no Docker CLI was available. |
| `harbor run -a oracle` / `-a nop` | Needs Docker. |
| Tests on Linux | WSL Ubuntu has Python 3.14 but no pytest, and nothing was installed. |
| Agent or model runs | No agent was run, so **difficulty is unmeasured**. The "hard" label in `task.toml` is the author's estimate. |
| `harbor check` (rubric review) | Uses a model API; not run. |

## Known limitations

- Linux-specific behaviour (socket close semantics, SQLite file locking on overlayfs)
  has not been exercised; validation was on Windows only.
- No crash-mid-transfer fault test (see `authoring/NOTES.md`, "Not done").
- `network_mode = "public"` is the Harbor template default. The task needs no network,
  but this setting was not tightened because Harbor's other values were not checked.
