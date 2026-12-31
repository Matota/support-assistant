#!/usr/bin/env bash
# Checks the alarms of the chart against alerts_test.yaml.
set -euo pipefail
cd "$(dirname "$0")/../.."
folder=$(mktemp -d)
chmod 755 "$folder"
helm template support-assistant deploy/chart -n customer -f deploy/test/values.yaml \
  --set monitoring.enabled=true --show-only templates/monitoring.yaml | python3 deploy/test/rules.py > "$folder/rules.yaml"
cp deploy/test/alerts_test.yaml "$folder"
docker run --rm -v "$folder:/work:ro" -w /work --entrypoint promtool prom/prometheus:v3.9.1 test rules alerts_test.yaml
