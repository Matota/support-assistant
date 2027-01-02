#!/usr/bin/env bash
# Sets off every alarm once, with real trouble. Run it after KEEP=1 install.sh.
# The waiting times are shortened here; alerts_test.yaml checks the real ones.
set -euo pipefail
cd "$(dirname "$0")/../.."

NS=customer
k() { kubectl -n $NS "$@"; }
sql() { k exec support-assistant-postgres-0 -- psql -U app -qAtc "$1"; }
trouble() { sql "TRUNCATE tickets"; k set env deploy/standins TROUBLE="$1" >/dev/null; k rollout status deploy/standins --timeout 60s >/dev/null; }
new_ticket() {
  k exec deploy/standins -- python -c "
import httpx2
httpx2.post('http://127.0.0.1:9000/new-ticket', json={'subject': 'No sound', 'text': 'I hear nothing when a message arrives.'}).raise_for_status()"
}
fires() { # name
  for _ in $(seq 45); do
    kubectl -n monitoring exec deploy/prometheus -- wget -qO- 'http://127.0.0.1:9090/api/v1/alerts' \
      | grep -q "\"alertname\":\"SupportAssistant$1\"[^}]*}[^}]*}[^}]*\"state\":\"firing\"" && { echo "fires: $1 ($SECONDS s)"; return; }
    sleep 2
  done
  echo "FAILED: $1 does not fire" >&2; exit 1
}

helm template support-assistant deploy/chart -n $NS -f deploy/test/values.yaml \
  --set monitoring.enabled=true --set monitoring.tokensPerDay=100 --show-only templates/monitoring.yaml \
  | python3 deploy/test/rules.py | sed -E 's/for: [0-9]+m/for: 5s/' > /tmp/rules.yaml
kubectl apply -f deploy/test/prometheus.yaml
kubectl -n monitoring create configmap rules --from-file=rules.yaml=/tmp/rules.yaml
kubectl -n monitoring rollout status deploy/prometheus --timeout 120s
for _ in $(seq 30); do
  kubectl -n monitoring exec deploy/prometheus -- wget -qO- 'http://127.0.0.1:9090/api/v1/alerts' | grep -q '"alerts":\[\]' && quiet=1 && break
  sleep 2
done
[ "${quiet:-}" ] || { echo "FAILED: an alarm goes off without trouble" >&2; exit 1; }

trouble "bad quotes"
for _ in $(seq 12); do new_ticket; done
fires Tokens
fires DraftsThrownAway

trouble "model down"
for _ in 1 2 3 4; do new_ticket; done
fires BackupModel

trouble "public notes"
new_ticket
until [ "$(sql "SELECT state FROM tickets")" = drafted ]; do sleep 1; done
sql "UPDATE tickets SET state = 'approved', reviewer = 'test', final = 'text', reviewed_at = now(), next_try = now()"
fires PublicNote
fires TicketsStuck

k scale deploy/support-assistant-worker --replicas 0 >/dev/null
sql "INSERT INTO tickets (id, created_at) VALUES (99, now() - interval '20 minutes')"
fires TicketsWait

k scale statefulset/support-assistant-postgres --replicas 0 >/dev/null
fires Down
