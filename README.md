# Support assistant

A support agent asks a question in their own words and gets the help articles, staff notes and old tickets that answer it, and only those that they may read.

This is the first step of an assistant that will draft answers to tickets. A draft can only be as good as the documents it is given, and it must never quote a document that the agent may not see. So the search comes first, and it calls no language model.

- [Design](docs/design.md): how it works, and what was decided against.
- [Evaluation](docs/evaluation.md): 60 test questions that run on every change, and what still goes wrong.
- [Search comparison](docs/search-comparison.md): keyword, vector and combined search on 70 questions.

## Try it

You need Docker and [uv](https://docs.astral.sh/uv/).

```sh
make up        # database, stand-in sign-in, 286 sample documents, service
make ask GROUP=everyone Q="customer asks for his money back"
make ask GROUP=billing  Q="customer asks for his money back"
make down      # stops, and deletes the data
```

The second question finds the refund policy and the first does not, because only the billing group may read it.

The help articles are real (from Zulip, Apache-2.0). The company, notes and tickets are made up. See [sample/README.md](sample/README.md).

## Work on it

```sh
docker compose up --wait postgres
make check test
make evaluate  # 60 test questions, fails when quality drops
make compare   # the search comparison
```

## Settings

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | Postgres with the `vector` extension |
| `OIDC_ISSUER`, `OIDC_AUDIENCE` | Which tokens to accept |
| `OIDC_KEYS_URL` | Where the identity provider publishes its keys |
| `OIDC_GROUPS_CLAIM` | The claim that lists a person's groups, `groups` by default |
| `MODEL_DIR` | The search model, already set in the image |

## Not built yet

Helpdesk connection, drafted answers, masking of personal data, metrics and alarms, installation with Helm. Documents are loaded from folders, not from a live wiki or helpdesk.
