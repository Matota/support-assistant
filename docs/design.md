# Design: search with permissions

## The problem

A support agent spends minutes on finding out what the company already knows. The answer is in a help article, in a staff note, or in a ticket that a colleague solved last year. A company cannot simply put all of it in one search box, because refund limits, discounts and security incidents are not for everybody.

This part must do two things: put the right document in the first five for 85% of questions, and never show a document to a person who may not read it.

## How it works

```mermaid
flowchart LR
    files["Help articles, notes,<br/>solved tickets"] --> load["Load: clean, cut,<br/>embed"]
    load --> db[("Postgres<br/>text, vectors, groups")]
    agent["Support agent"] -- "question + token" --> api["Search service"]
    idp["Customer's identity<br/>provider"] -- "public keys" --> api
    api -- "only rows for<br/>these groups" --> db
```

**Loading.** One command reads one source. It removes page layout, puts shared parts of articles in place, and cuts each document at its headings into pieces of at most 128 tokens. A piece keeps the title and heading, because "Tap **Mute**" means little alone. Unchanged documents are skipped. A whole source is loaded in one transaction, so a search never sees half of it.

**Searching.** The service checks the token, takes the groups from it, and runs one SQL query. The query first selects the rows for those groups. It ranks them by meaning (vectors) and by rare words (keywords), then combines the two. The pieces before and after a match come along, because a ticket's solution follows its question. The answer also says whether the search is confident.

## Permissions

- Each document lists the groups that may read it. The `everyone` group means every signed-in agent.
- A note or ticket that does not name a group stops the load. The other choices are to guess, or to hide it silently.
- A person's groups come from the signed token only. The request cannot name them.
- Rows are filtered before they are ranked. So a forbidden document cannot appear, and cannot use up a place that an allowed one should have.
- A changed permission works as soon as the source is loaded again, even when the text is the same. **Until then the old permission applies.** How often to load is a question for each customer.

## Decisions

| Decision | Instead of | Why | Price |
|---|---|---|---|
| Postgres with pgvector | A separate vector database | Text, vectors and permissions are in one transaction and one query. One system to back up. | Slower with many pieces, see below |
| Compare every allowed piece, no vector index | An HNSW index | An index finds the nearest pieces first and filters afterwards, so a person with few rights can get too few results. The comparison is exact and took 26 ms for about 2,200 pieces, model included. | Time [grows with the number of pieces](system-design.md#10-capacity): 0.2 s at 11,000 and 1.1 s at 54,000. |
| Small model inside the service | An embedding API | Documents and questions stay in the customer's network, and it works without internet access. | A larger model would find more. It handles English only. |
| Groups from the identity provider | An own table of rights | The customer already manages them there. | A person who leaves a group keeps access until the token expires, so tokens should be short |
| Cut at headings | Fixed lengths | An answer usually sits under one heading. | Very short sections become small pieces |

## When something fails

| What happens | What the service does |
|---|---|
| Token missing, expired, or for another app | 401 |
| Identity provider does not answer | 503, not 401, so nobody hunts for a wrong password |
| Database does not answer | 503 within 3 seconds, and `/readyz` fails |
| A document cannot be read | The load stops, names the document, and the old version stays |
| The folder is empty, or more than half is gone | The load refuses, unless started with `--allow-removal` |

## Privacy

- Questions are not written to the log, because they can hold customer details. Each response has a request number that is in the log.
- ONNX Runtime, which runs the model, reports its use to Microsoft by default. That is switched off, and a test checks it.
- The sample uses no customer data. With a real customer, personal data in old tickets must be masked **before** loading. That is not built yet.

## Known limits

- One list of groups for each document. Rules such as "only tickets of my own region" would need more.
- Azure's Entra ID leaves the groups out of the token for people in very many groups. They would find too little, never too much.
- It says when it is unsure, but notices only 3 of 10 questions that have no answer. The drafting step must be able to say "I do not know". See [evaluation.md](evaluation.md).
