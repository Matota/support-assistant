# Support assistant

A new support ticket gets a suggested reply, written from the company's own help articles, staff notes and old tickets, with a source for each paragraph. When the documents do not answer the question, it says so. A person changes and approves the reply, and only then is it added to the ticket as a private note. The assistant never writes to a customer.

There is also a search for agents, which finds only what each of them may read.

- [System design](docs/system-design.md): how all parts fit together, what limits them, and how it would grow.
- [Drafted replies](docs/drafts.md): the way of a ticket, attacks, and what happens when something fails.
- [Personal data and attacks](docs/privacy.md): what the AI model gets to see, and what a reply can never hold.
- [Search](docs/design.md): how it works, and what was decided against.
- [Install it in a customer's cloud](docs/install.md) with Helm, and [what to do when an alarm goes off](docs/runbook.md)
- [Connect Freshdesk](docs/freshdesk.md)
- [Demo](docs/demo.md): five minutes, with every command.
- [Evaluation](docs/evaluation.md): 60 test questions that run on every change, and what still goes wrong.
- [Cost and speed](docs/cost-and-speed.md): where the time and the money go, and what was tried.
- [Search comparison](docs/search-comparison.md): keyword, vector and combined search on 70 questions.

## Try it

You need Docker and [uv](https://docs.astral.sh/uv/).

```sh
make up        # everything, with 286 sample documents and stand-ins for Freshdesk and the AI model
make ticket S="No sound" T="I hear nothing when a message arrives"
# open http://localhost:8000, read the draft and approve it
make ask GROUP=everyone Q="customer asks for his money back"
make ask GROUP=billing  Q="customer asks for his money back"
make down      # stops, and deletes the data
```

The stand-in for the AI model only repeats a sentence. For real drafts, there are three ways:

```sh
# Claude: better drafts, costs money
AI_BASE_URL=https://api.anthropic.com ANTHROPIC_API_KEY=... make up

# Ollama: free, and the ticket stays on your machine
ollama pull qwen3.5:9b
AI_PROVIDER=ollama AI_BASE_URL=http://host.docker.internal:11434 make up

# Groq: free and fast, with a key from https://console.groq.com/keys
AI_PROVIDER=groq AI_BASE_URL=https://api.groq.com/openai/v1 GROQ_API_KEY=... make up
```

Ollama must be version 0.31.2 or later. `qwen3.5:9b` is a 6.6 GB download and needs 16 GB of memory. With 8 GB, use `qwen3.5:4b` (3.3 GB) and add `AI_MODEL=qwen3.5:4b`. Leave out models that end in `-mlx`, which can ignore the form of the answer, and in `cloud`, which send the ticket to Ollama's servers.

Groq's free plan allows [100 drafts, or 200,000 tokens, a day](https://console.groq.com/docs/rate-limits), and 8,000 tokens a minute (December 2026). That should be enough for one run of the 70 test drafts a day, but not for a real support team.

The second `make ask` finds the refund policy and the first does not, because only the billing group may read it.

The help articles are real (from Zulip, Apache-2.0). The company, notes and tickets are made up. See [sample/README.md](sample/README.md).

## Work on it

```sh
docker compose up --wait postgres
make check test
make evaluate  # 60 test questions, fails when quality drops
make compare   # the search comparison
make evaluate-masking  # how much personal data is hidden
make evaluate-attacks  # 20 attacks on a model that obeys them all
AI_PROVIDER=ollama make evaluate-drafts     # a model on your machine writes 70 drafts
AI_PROVIDER=groq GROQ_API_KEY=... make evaluate-drafts  # the same with Groq, once a day
ANTHROPIC_API_KEY=... make evaluate-drafts  # the same with Claude, which costs money
```

Each run is kept. `make score` lets you judge 30 drafts yourself, and `make report` compares the runs by quality, speed and price.

To try the installation on your own machine, with Docker, `helm` and `kubectl`:

```sh
docker build -t support-assistant:0.1.0 .
deploy/test/cluster.sh   # an empty k3s cluster in Docker
export KUBECONFIG=/tmp/k3s.yaml
KEEP=1 deploy/test/install.sh
deploy/test/alarms.sh    # sets off each alarm
docker rm -fv support-assistant-k3s
```

## Settings

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | Postgres with the `vector` extension |
| `OIDC_ISSUER`, `OIDC_AUDIENCE` | Which tokens to accept |
| `OIDC_KEYS_URL` | Where the identity provider publishes its keys |
| `OIDC_GROUPS_CLAIM` | The claim that lists a person's groups, `groups` by default |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_AUTHORIZE_URL`, `OIDC_TOKEN_URL` | For signing in to the review page. The address to come back to is `PUBLIC_URL` and `/signed-in`. |
| `PUBLIC_URL`, `SESSION_KEY` | Where the page is, and at least 32 random characters |
| `APPROVER_GROUP` | Who may read tickets and approve drafts |
| `WEBHOOK_SECRET` | At least 32 random characters, the same as in Freshdesk |
| `FRESHDESK_URL`, `FRESHDESK_API_KEY` | The helpdesk (worker only) |
| `WORDS_TO_KEEP` | Product words that must not be taken for names, with commas between (worker only) |
| `AI_PROVIDER` | Who writes the drafts (worker only): `claude` by default, `ollama` or `groq` |
| `ANTHROPIC_API_KEY`, `GROQ_API_KEY` | Only the one for the provider |
| `AI_MODEL`, `AI_BASE_URL` | By default `claude-opus-5-6`, `qwen3.5:9b` or `openai/gpt-oss-120b`, at the provider's usual address |
| `AI_EFFORT` | How long the model thinks: `low`, `medium` or `high`. By default `medium` for Claude and `low` for Groq. |
| `AI_BACKUP_PROVIDER`, `AI_BACKUP_MODEL`, `AI_BACKUP_BASE_URL` | Writes the draft when the first model fails. It gets the same tickets. Off by default. |
| `MODEL_DIR` | The search model, already set in the image |

## Not built yet

**Use invented tickets until a customer has agreed to [what is hidden and what is not](docs/privacy.md).** Documents are loaded from folders, not from a live wiki or helpdesk.
