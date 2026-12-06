#!/usr/bin/env bash
# Onboard a new tenant/domain WITHOUT touching cluster config or redeploying
# anything else. This is the "dynamic domain mapping" mechanism:
#   1. Generate a values-<tenant>.yaml from the template.
#   2. helm upgrade --install creates a brand-new namespace + Deployment +
#      Service + Ingress (with its own TLS cert via cert-manager) for just
#      that tenant. Every other tenant's resources are untouched.
#
# Usage: ./add-tenant.sh user4 user4.example.com
set -euo pipefail

TENANT="${1:?usage: add-tenant.sh <tenant> <domain>}"
DOMAIN="${2:?usage: add-tenant.sh <tenant> <domain>}"
IMAGE_REPO="${IMAGE_REPO:-ghcr.io/pandey-raghvendra/devops-assignment-k8s/website-app}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
# No sane default for a pod-reachable broker — require it explicitly rather
# than silently defaulting to a localhost address that only works outside k8s.
KAFKA_BROKER="${KAFKA_BROKER:?set KAFKA_BROKER, e.g. 172.31.80.88:9092 (node3's private IP)}"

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
