#!/usr/bin/env bash
# Generate load against a tenant's /load endpoint to trigger HPA scale-up.
# Requires `hey` (https://github.com/rakyll/hey) — `brew install hey`.
#
# Usage: ./load-test.sh https://user1.example.com 200 20
set -euo pipefail

URL="${1:?usage: load-test.sh <url> <total-requests> <concurrency>}/load"
TOTAL="${2:-500}"
CONCURRENCY="${3:-20}"

echo "Hammering ${URL} with ${TOTAL} requests at concurrency ${CONCURRENCY} ..."
hey -n "${TOTAL}" -c "${CONCURRENCY}" "${URL}"

echo
echo "Watch scaling with:"
echo "  kubectl get hpa -n <namespace> -w"
echo "  kubectl get pods -n <namespace> -w"
