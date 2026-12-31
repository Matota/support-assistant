#!/usr/bin/env bash
# An empty Kubernetes in Docker, with our image in it. Remove it with:
#   docker rm -fv support-assistant-k3s
set -euo pipefail
name=support-assistant-k3s

docker run -d --name $name --privileged -p 127.0.0.1:6443:6443 rancher/k3s:v1.35.0-k3s1 \
  server --disable traefik,metrics-server,servicelb >/dev/null
for _ in $(seq 60); do
  docker exec $name kubectl -n kube-system rollout status deploy/coredns --timeout 60s >/dev/null 2>&1 && ready=1 && break
  sleep 2
done
[ "${ready:-}" ] || { docker logs --tail 20 $name; exit 1; }
docker save support-assistant:0.1.0 | docker exec -i $name ctr -n k8s.io images import - >/dev/null
(umask 077; docker exec $name cat /etc/rancher/k3s/k3s.yaml > /tmp/k3s.yaml)
echo "Ready. Now: export KUBECONFIG=/tmp/k3s.yaml"
