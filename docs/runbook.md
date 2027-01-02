# When an alarm goes off

All commands are for the namespace `support-assistant`. Start with:

```sh
kubectl -n support-assistant get pods
kubectl -n support-assistant logs deploy/support-assistant-worker --since=1h | grep -E 'ERROR|WARNING'
```

Logs hold ticket numbers, and never what is in a ticket.

## A customer may be able to read an internal note

**Act now.** Freshdesk did not confirm that a note is private.

1. Stop the notes: `kubectl -n support-assistant scale deploy/support-assistant-worker --replicas 0`
2. Find the ticket: the log line `gave up on a ticket` with `may be visible to the customer`.
3. Open that ticket in Freshdesk, and look at it as the customer. Delete the note if it is public.
4. Tell the support lead what the customer could read.
5. Find out what changed at Freshdesk before you scale back to 1.

## New tickets and the review page do not work

No copy of the service reaches the database, or none is running.

- Pods in `Init:Error`: read `kubectl -n support-assistant logs <pod> -c migrate`. Usually the database is down, or its password was changed.
- `ImagePullBackOff`: the registry or its password.
- `OOMKilled` in `kubectl describe pod`: raise `app.resources.limits.memory`.
- Did it start with an update? `helm rollback support-assistant -n support-assistant --wait`

Tickets are not lost at once: Freshdesk repeats its call every 30 minutes, up to 48 times.

## Tickets wait too long

The page works, but nobody writes drafts or notes.

- Is the worker running? It needs up to a minute to load its models.
- `step failed, will try again` in the log says who does not answer: Freshdesk or the AI provider. Look at their status page. It goes on by itself.
- `Rate limit reached` with Groq: the free plan is used up for today.
- It works, but too slowly: `helm upgrade ... --set worker.replicas=2`. Mind the limit of Freshdesk calls for a minute.

## Tickets are stuck

They failed eight times, and nobody tries again. The page lists them under *Stuck*, with the reason. After fixing the cause:

```sh
kubectl -n support-assistant exec deploy/support-assistant-worker -- assistant retry <ticket>
```

"The ticket is gone" needs no repair. To make the alarm stop, reject it in the database: `UPDATE tickets SET state = 'rejected', reviewer = '<you>', gave_up = false WHERE id = <ticket>`.

## Many drafts are thrown away

More than 40% of at least 10 drafts in six hours failed a check. Agents get no draft, but nothing wrong was shown.

- Open some tickets on the page. Each one says why.
- "A quoted passage is not in its source": was the AI model changed? Run `make evaluate-drafts` with the old and the new one.
- An address, amount or number that is not in the source, in many tickets: perhaps somebody is trying to misuse the assistant. Read those tickets.

## The backup writes the drafts

The first AI model failed at least three times in half an hour. Agents still get drafts, perhaps weaker ones.

- The log line `the first AI model failed, asking the backup` says why.
- `AuthenticationError` or `PermissionDeniedError`: the key. Put a new one in the secret, and restart the worker.
- `RateLimitError`: the limit or the budget at the provider.
- `APITimeoutError` or `InternalServerError`: look at the provider's status page. The worker tries it again every five minutes, and goes back to it by itself.

If the backup fails too, tickets wait and the log says `step failed, will try again`.

## More AI tokens than planned

- More tickets than usual? Look at *Drafts per hour* on the dashboard.
- The same number of tickets, but longer ones? Perhaps a flood of long messages.
- To stop spending at once, scale the worker to 0. Tickets wait and are not lost.
- If the use is right, raise `monitoring.tokensPerDay`.
