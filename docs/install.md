# Install it in a customer's cloud

The assistant runs in the customer's own Kubernetes (1.30 or later). Tickets, documents and drafts stay in their database. Only the ticket, [without the personal data that we can find](privacy.md), and five passages go to the AI provider that they choose.

## What the customer needs

| | |
|---|---|
| Kubernetes | About 0.5 CPU and 2 GB of memory for the assistant. An ingress controller with a certificate. |
| Postgres | Version 18 with the `vector` extension, such as a managed one of their cloud, with backups on. The user must be allowed to run `CREATE EXTENSION`. |
| Sign-in | An OpenID Connect app in Okta, Entra ID, Google or Keycloak, with the address `https://<host>/signed-in` to come back to, and the person's groups in the token |
| Freshdesk | An API key of an agent who sees all tickets |
| AI provider | A key for Claude or Groq, or an Ollama server |
| Outgoing calls | Port 443 to these three, and 5432 to the database |

## Install

**1. Put the image into their registry.** Nothing is loaded from the internet later, because the search model and the model for names are in the image.

```sh
docker build -t registry.example.com/support-assistant:0.1.0 .
docker push registry.example.com/support-assistant:0.1.0
```

**2. Create the secret.** Write `secrets.env`, and delete it afterwards. No password is in the values file or in Helm's history.

```sh
DATABASE_URL=postgresql://user:password@host:5432/assistant?sslmode=require
SESSION_KEY=       # openssl rand -hex 32
WEBHOOK_SECRET=    # openssl rand -hex 32, the same as in Freshdesk
OIDC_CLIENT_SECRET=
FRESHDESK_API_KEY=
ANTHROPIC_API_KEY= # or GROQ_API_KEY, or both with a backup, or neither with Ollama
```

Remove the comments, then:

```sh
kubectl create namespace support-assistant
kubectl -n support-assistant create secret generic support-assistant --from-env-file=secrets.env
```

**3. Write `values.yaml`.** Helm names each setting that is missing. All settings are in [the chart's values](../deploy/chart/values.yaml).

```yaml
image: { repository: registry.example.com/support-assistant }
settings:
  publicUrl: https://assistant.example.com
  approverGroup: support
  freshdeskUrl: https://example.freshdesk.com
  oidc:
    issuer: https://example.okta.com
    audience: support-assistant
    clientId: "..."
    keysUrl: https://example.okta.com/oauth2/v1/keys
    authorizeUrl: https://example.okta.com/oauth2/v1/authorize
    tokenUrl: https://example.okta.com/oauth2/v1/token
  # ai: { backup: { provider: groq } } # a second provider for when the first one fails. It gets the tickets too.
ingress: { enabled: true, className: nginx, host: assistant.example.com, tlsSecretName: assistant-tls }
documents: { existingClaim: documents }
monitoring: { enabled: true } # with the Prometheus operator
```

**4. Install.**

```sh
helm install support-assistant deploy/chart -n support-assistant -f values.yaml --wait
```

**5. Load the documents.** Copy them to the volume `documents`, in the folders `help-center`, `notes` and `tickets`. They are loaded every night, and now with:

```sh
kubectl -n support-assistant create job --from=cronjob/support-assistant-load first-load
```

**6. Connect [Freshdesk](freshdesk.md)**, write a ticket, and approve its draft.

To try it without a database, set `postgres.enabled: true`, add `POSTGRES_PASSWORD` to the secret, and use `support-assistant-postgres` as the host. It is one copy without backups, so it is not for real tickets.

## Update, and go back

```sh
helm upgrade support-assistant deploy/chart -n support-assistant -f values.yaml --rollback-on-failure --timeout 5m
helm rollback support-assistant -n support-assistant --wait
```

A version that does not start is taken back by itself, while the old one keeps answering. (Helm 3 calls the option `--atomic`.)

**The database does not go back.** So a change to it must also suit the version before: first add a column, and remove the old one only a version later. Make a backup before each update.

After changing the secret, restart: `kubectl -n support-assistant rollout restart deploy`.

## What has been tested

`deploy/test/install.sh` runs on every change, in an empty k3s cluster, with stand-ins for Freshdesk, the AI model and the sign-in:

- install, load 286 documents, and draft a ticket
- the AI model fails, and the backup writes the draft
- update while a client calls the service about 15 times a second for a minute: no call may fail
- a bad update goes back by itself, and drafts still work
- go back by hand, and remove
- a pod of another namespace reaches the page, but not the numbers or the database

`deploy/test/alarms.sh` sets off each alarm with real trouble. It is run by hand. `alerts_test.yaml` checks on every change when each alarm goes off, and when not.

**Not tested:** a managed Kubernetes such as EKS or AKS, a managed database, an ingress with a certificate, and the Prometheus operator itself. The cluster only accepted the objects for it.

## Decisions

| Decision | Instead of | Why | Price |
|---|---|---|---|
| Every pod updates the database before it starts | A Helm hook | Works the same for the first installation, an update and a restart. A lock lets only one do it. | Pods start a few seconds later |
| The customer creates the secret | Passwords in the values | Values end up in Git and in Helm's history | One more step. With many customers, use the External Secrets operator. |
| Page and worker are separate | One pod for both | The page stays up when the worker is busy. The page never gets the helpdesk or AI key, and the worker never gets the sign-in secret. | Two things to watch |
| Prometheus and Grafana | A service in our own cloud | Most customers with Kubernetes have it, and no numbers leave their cloud | We only see trouble if they tell us |
| Tickets table and logs as the trace of a ticket | Langfuse | Langfuse needs ClickHouse, Redis and file storage besides Postgres. That is more than the assistant itself. Ticket, draft, final text, reviewer, model and tokens are in one row. | No view of a single model call. Look again when there is more than one call for a ticket. |
