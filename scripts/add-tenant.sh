#!/usr/bin/env bash
# adds a new tenant without touching anything else - just a new values file + helm install
# usage: ./add-tenant.sh user4 user4.example.com
set -euo pipefail

TENANT="${1:?usage: add-tenant.sh <tenant> <domain>}"
DOMAIN="${2:?usage: add-tenant.sh <tenant> <domain>}"
IMAGE_REPO="${IMAGE_REPO:-ghcr.io/pandey-raghvendra/devops-assignment-k8s/website-app}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
# no sane default here, localhost only works outside k8s
KAFKA_BROKER="${KAFKA_BROKER:?set KAFKA_BROKER, e.g. 172.31.80.88:9092}"

VALUES_FILE="helm/values-${TENANT}.yaml"

cat > "$VALUES_FILE" <<EOF
tenant: ${TENANT}
namespace: ${TENANT}
domain: ${DOMAIN}
image:
  repository: ${IMAGE_REPO}
  tag: ${IMAGE_TAG}
kafka:
  broker: "${KAFKA_BROKER}"
  topic: website-events
EOF

echo "Generated ${VALUES_FILE}"

helm upgrade --install "${TENANT}-website" ./helm/website-chart \
  -f "${VALUES_FILE}" \
  --namespace "${TENANT}" \
  --create-namespace \
  --wait --timeout 2m

echo "Tenant '${TENANT}' is live at https://${DOMAIN} (no other tenant or cluster config touched)"
