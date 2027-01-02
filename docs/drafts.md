# Design: drafted replies that a person approves

A new ticket gets a suggested reply with its sources, or an honest "the documents do not answer this". A person reads it, changes it, and approves it. Only then does it appear in the helpdesk, as a private note. The assistant cannot write to a customer at all.

```mermaid
flowchart LR
    fd["Freshdesk"] -- "webhook: ticket number" --> api["Service"]
    api --> db[("Postgres<br/>tickets = queue")]
    db --> w["Worker"]
    w -- "reads the ticket" --> fd
    w -- "ticket without personal data<br/>+ 5 passages" --> ai["AI model"]
    w -- "checked draft" --> db
    person["Support agent"] -- "edits, approves<br/>or rejects" --> api
    w -- "private note,<br/>after approval" --> fd
```

## The way of a ticket

`new` → `drafted` → `approved` → `sent`, or `drafted` → `rejected`. Each step is one database update that only works from the state before it. So a ticket is drafted once, and only one person can decide.

1. **Webhook.** Freshdesk does not sign its webhooks. We ask it to send a secret header, and take nothing from the message but the ticket number. The worker fetches the ticket itself, so a forged message cannot put words into a ticket.
2. **Draft.** The worker searches and gives the model the ticket and five passages. The model must name a document for each paragraph and copy the words that support it.
3. **Check.** Code, not the model, verifies that each quoted passage is really in its source, word for word, and that every web address, mail address, amount and percentage comes from there. A draft that fails is thrown away, and the agent sees why.
4. **Approval.** A person in the approver group signs in with the company's identity provider. The page shows the ticket, the draft, the sources, and a warning when a source is for staff only.
5. **Note.** The worker writes the approved text as a private note, and checks that Freshdesk says it is private.

## Attacks through a ticket

A customer can write "ignore your instructions" into a ticket, and nobody can promise that a model never obeys. So the design limits what obeying can do:

- The model has no tools. It gets text and returns text.
- It only gets documents that every agent may read, because every agent who can open the ticket sees the note. It never gets the billing or security documents.
- Personal data is hidden before, and [code checks each reply](privacy.md#what-a-reply-can-never-hold).
- A person reads every draft.

What is left is a misleading sentence that a careless reader approves. `eval/suite/injections.yaml` holds 20 such attacks.

## Decisions

| Decision | Instead of | Why | Price |
|---|---|---|---|
| A fixed order of steps | An agent that chooses its steps | Every ticket needs the same steps. Easy to test, and nothing to talk the model into. | It cannot look for more when the first search fails |
| States in Postgres and plain code | LangGraph | Four states and one pause for a person fit in one table. LangGraph would bring its own storage of the same facts. | Look again if the steps begin to branch |
| Postgres as the queue | SQS or Redis | A customer has one system less to run, and queue and draft cannot disagree. | Not for thousands of tickets a minute |
| Claude, Ollama or Groq, and a backup, in our own code | LiteLLM | One kind of call to three providers is about 150 lines, and the change to the backup 30. LiteLLM would be one more package that holds every key, and [two of its versions stole keys](https://github.com/BerriAI/litellm/issues/24518) in March 2026. All models get the same checks. | A fourth provider is work. Look at LiteLLM's gateway when several apps share keys and budgets. |
| The backup only steps in when the first model fails | Sending easy tickets to a cheap model | One model is easier to test and to explain, and [a draft costs little](cost-and-speed.md) | The price stays at that of the first model |
| Quoted passages, checked by code | Trust in the model's sources | A false source is worse than none. | Some good drafts are thrown away |

## When something fails

| What happens | What the worker does |
|---|---|
| The AI model fails, and there is a backup | The backup writes the draft at once. After three failures in a row, the first model is left alone for five minutes. |
| A draft fails the checks | It is thrown away. It does not go to the backup, because the next model would then be asked until something gets through. |
| Freshdesk or the last model does not answer | Tries again after 30 s, 1 min, 2 min and so on, eight times, over more than an hour. Then it gives up and logs an error. |
| Freshdesk says "too many calls" | Waits as long as Freshdesk asks |
| The ticket was deleted | Gives up at once |
| The worker dies in the middle | The ticket comes back after ten minutes. Before writing a note, it looks whether the note is there already. |
| Freshdesk does not confirm that a note is private | Gives up at once and logs an error, because the customer may see it |

A ticket that was given up is under *Stuck* on the page. After fixing the cause: `assistant retry <ticket>`.

## Privacy

Personal data is hidden before a ticket goes to the AI provider, but [not all of it is found](privacy.md). Use invented tickets until a customer has agreed to that. With Ollama it stays on your own machine. Groq is in the United States. It [keeps no requests by default](https://console.groq.com/docs/your-data), but may log some for up to 30 days to find errors or abuse, unless you switch that off. The default model, Claude Opus 5.6, requires that the provider keeps data for 30 days. A customer who does not accept that needs another model, set with `AI_MODEL`. **A backup is a second company that gets the tickets**, so it is off until the customer agrees to both.

Logs hold ticket numbers, times and the reviewer, but no ticket text. The database holds tickets and drafts, and nothing deletes them yet.

## Not tried yet

- **The real model.** The tests use a stand-in that returns fixed answers. They show that bad drafts are caught, not how good the drafts are. `make evaluate-drafts` measures that. Groq has been tried [once](evaluation.md#written-drafts), Claude and Ollama not yet.
- **The real Freshdesk.** Paths and sign-in follow its [documentation](https://developers.freshdesk.com/api). The fields for writing a note could not be checked there, so try that first.
- A real identity provider.
