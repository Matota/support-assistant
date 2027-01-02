#!/usr/bin/env bash
# Installs the chart in an empty cluster, and proves that it works, survives an
# update, goes back after a bad one, and leaves nothing open.
#
# Needs helm and kubectl, pointing at a cluster that you can throw away, and the
# image support-assistant:0.1.0 in it. See docs/install.md.
set -euo pipefail
cd "$(dirname "$0")/../.."

NS=customer
k() { kubectl -n $NS "$@"; }
sql() { k exec support-assistant-postgres-0 -- psql -U app -Atc "$1"; }
step() { printf '\n== %s (%s s)\n' "$1" "$SECONDS"; }
fail() { echo "FAILED: $1" >&2; k get pods >&2; exit 1; }
wait_for() { # what, SQL, expected
  for _ in $(seq 60); do [ "$(sql "$2")" = "$3" ] && return; sleep 1; done
  sql "SELECT id, state, last_error FROM tickets" >&2; fail "$1"
}
new_ticket() {
  k exec deploy/standins -- python -c "
import httpx2
httpx2.post('http://127.0.0.1:9000/new-ticket', json={'subject': 'No sound', 'text': 'I hear nothing when a message arrives.'}).raise_for_status()"
}
# Calls the service from a pod. Prints the status, or "closed".
status() { # namespace, address
  kubectl -n "$1" exec deploy/"$([ "$1" = $NS ] && echo standins || echo visitor)" -- python -c "
import httpx2
try: print(httpx2.get('$2', timeout=3).status_code)
except httpx2.TransportError: print('closed')"
}

step "What the customer has"
kubectl create namespace $NS
password=$(openssl rand -hex 16)
k create secret generic support-assistant \
  --from-literal=POSTGRES_PASSWORD="$password" \
  --from-literal=DATABASE_URL="postgresql://app:$password@support-assistant-postgres:5432/app" \
  --from-literal=SESSION_KEY="$(openssl rand -hex 32)" \
  --from-literal=WEBHOOK_SECRET="$(openssl rand -hex 32)" \
  --from-literal=OIDC_CLIENT_SECRET=local-client-secret \
  --from-literal=FRESHDESK_API_KEY=local-freshdesk-key \
  --from-literal=ANTHROPIC_API_KEY=stand-in \
  --from-literal=GROQ_API_KEY=stand-in
k create configmap standins --from-file=dev/standins.py
k apply -f deploy/test/customer.yaml
k rollout status deploy/standins --timeout 180s
tar -C sample -cf - help-center | k exec -i deploy/standins -- tar -C /documents -xf -
tar -C sample/internal -cf - notes tickets | k exec -i deploy/standins -- tar -C /documents -xf -

step "Install"
helm install support-assistant deploy/chart -n $NS -f deploy/test/values.yaml --wait --timeout 5m >/dev/null
k get pods

step "Load the documents"
k create job --from=cronjob/support-assistant-load first-load
k wait --for=condition=complete job/first-load --timeout 240s
sql "SELECT source, count(*) FROM documents GROUP BY source ORDER BY source"

step "A ticket gets a draft"
new_ticket
wait_for "no draft" "SELECT count(*) FROM tickets WHERE state = 'drafted' AND draft IS NOT NULL" 1

step "The AI model fails, and the backup writes the draft"
k set env deploy/standins TROUBLE="model down" >/dev/null
k rollout status deploy/standins --timeout 60s
# A new stand-in counts its tickets from 1 again.
sql "TRUNCATE tickets" >/dev/null
new_ticket
wait_for "no draft from the backup" "SELECT count(*) FROM tickets WHERE state = 'drafted' AND draft IS NOT NULL" 1
k logs deploy/support-assistant-worker | grep -q '"backup": true' || fail "the draft is not from the backup"
k set env deploy/standins TROUBLE- >/dev/null
k rollout status deploy/standins --timeout 60s
sql "TRUNCATE tickets" >/dev/null
new_ticket
wait_for "no draft afterwards" "SELECT count(*) FROM tickets WHERE state = 'drafted'" 1

step "Who may call what"
kubectl create namespace visitor
kubectl -n visitor create deployment visitor --image=support-assistant:0.1.0 -- sleep 3600
kubectl -n visitor rollout status deploy/visitor --timeout 60s
pod=$(k get pod -l app.kubernetes.io/component=app -o jsonpath='{.items[0].status.podIP}')
db=$(k get pod support-assistant-postgres-0 -o jsonpath='{.status.podIP}')
[ "$(status visitor "http://$pod:8000/healthz")" = 200 ] || fail "the page is not open"
[ "$(status visitor "http://$pod:9090/metrics")" = closed ] || fail "anybody can read the numbers"
kubectl -n visitor exec deploy/visitor -- python -c "
import socket
try: socket.create_connection(('$db', 5432), 3); raise SystemExit('the database is open to anybody')
except OSError: pass" || fail "database"

step "An update, while people use it"
k exec deploy/standins -- python -c "
import collections, httpx2, time
seen, end = collections.Counter(), time.time() + 60
while time.time() < end:
    try: seen[httpx2.get('http://support-assistant-app/readyz', timeout=5).status_code] += 1
    except httpx2.TransportError as error: seen[type(error).__name__] += 1
    time.sleep(0.05)
print(dict(seen))
raise SystemExit(set(seen) != {200})" &
calls=$!
sleep 2
helm upgrade support-assistant deploy/chart -n $NS -f deploy/test/values.yaml \
  --set settings.wordsToKeep="Zulip\,Jitsi Meet" --set settings.approverGroup=support-team --wait --timeout 3m >/dev/null
wait $calls || fail "calls failed during the update"

step "A bad update goes back by itself"
if helm upgrade support-assistant deploy/chart -n $NS -f deploy/test/values.yaml \
  --set image.tag=does-not-exist --set image.pullPolicy=Never --rollback-on-failure --timeout 30s 2>/tmp/upgrade.log; then
  fail "a bad update was accepted"
fi
tail -1 /tmp/upgrade.log
k rollout status deploy/support-assistant-app deploy/support-assistant-worker --timeout 120s
new_ticket
wait_for "no draft after going back" "SELECT count(*) FROM tickets WHERE state = 'drafted'" 2

step "Go back by hand"
helm rollback support-assistant 1 -n $NS --wait --timeout 3m
helm history support-assistant -n $NS
new_ticket
wait_for "no draft after the rollback" "SELECT count(*) FROM tickets WHERE state = 'drafted'" 3

[ -z "${KEEP:-}" ] || exit 0 # for alarms.sh

step "Remove"
helm uninstall support-assistant -n $NS --wait >/dev/null
echo "Left on purpose, because it holds the data: $(k get pvc -o name | tr '\n' ' ')"
kubectl delete namespace $NS visitor --wait=false
step "All good"
