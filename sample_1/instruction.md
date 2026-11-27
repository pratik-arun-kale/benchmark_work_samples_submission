# Transfers must move money exactly once

The ledger service in `/app` (see `/app/README.md`) runs in production as several API
processes behind a load balancer, all started with the same `--db` file. Clients give every
transfer they want to make its own `request_id`, and they resend the same request, with the
same `request_id`, whenever they are not sure it went through: the reply timed out, the
connection dropped, or the process restarted. The resend can reach any process, and it can
arrive while the first copy is still being handled.

Finance reconciled last month's books and found transfers that were applied twice,
accounts that went below zero, and a total across all accounts that no longer matched the
money that had been put in.

Change the service so that the following hold, whatever happens to connections and
replies, whichever processes receive the requests, however many requests run at the same
time, and across restarts of any or all processes:

1. **One `request_id`, at most one transfer.** A `request_id` moves money at most once.
   Every reply for a `request_id` that moved money is `201` and carries the same
   `transfer_id`, `from`, `to` and `amount`.
2. **A reused `request_id` is not a new transfer.** A request whose `request_id` already
   moved money with a different `from`, `to` or `amount` is refused with `409` and changes
   nothing.
3. **No account goes below zero.** A transfer the source account cannot cover at the moment
   it is applied is refused with `422` and changes nothing. A refused transfer does not use
   up its `request_id`: if the same request is sent again later, it is judged again on the
   balances at that time.
4. **Money is conserved.** After any mix of requests, each balance equals its starting
   balance plus what the transfers that moved money credited it, minus what they debited
   it, and the total across all accounts is unchanged.
5. **Every request gets a definite answer.** Under any load, every well-formed transfer
   request is answered with `201`, `409` or `422` (or `404` for an unknown account), never
   with a `5xx`.

The routes, request bodies, status codes and the `transfer_id` field stay as
`/app/README.md` describes them. The service must keep running with
`python -m ledger.server --port <port> --db <file>`, standard library only. Several
processes on different ports with the same `--db` file must work together. How you store
things in that file is up to you; it always starts empty.
