# Multi-Tenant Website Hosting Platform - DevOps Assignment

A small Flask app deployed per-tenant into isolated namespaces (`user1`,
`user2`, `user3`), fronted by TLS ingress (Let's Encrypt + nip.io DNS),
autoscaled with HPA, monitored with Prometheus/Grafana, deployed via
GitHub Actions with automatic rollback, and wired to a Kafka event
pipeline (`WebsiteCreated` on pod start, `DeploymentSucceeded`/
`DeploymentRolledBack` from the pipeline).

Runs on a self-managed k3s cluster on 4 AWS EC2 instances, not managed
EKS/AKS/GKE and not minikube.

Infra's been torn down after capturing proof (see Teardown below) to avoid
ongoing AWS cost - the URLs above won't resolve anymore. A short recording
of it live is at [`proof/live-demo.mp4`](proof/live-demo.mp4): all 3
tenants responding over HTTPS, a green CI/CD run, and Grafana showing real
node/pod data.

## What's here / proof

| Area | Code | Proof |
|---|---|---|
| Multi-tenant + TLS + dynamic domains | [`helm/website-chart`](helm/website-chart), [`helm/values-user*.yaml`](helm/values-user1.yaml) | [`proof/kubectl-get-all.txt`](proof/kubectl-get-all.txt), [`proof/tls-proof.txt`](proof/tls-proof.txt), [`screenshots/02-04`](screenshots/) |
| CI/CD, rollback, Kafka trigger | [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) | [`screenshots/01`](screenshots/01-cicd-pipeline-success.jpg), [a run](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions), [`proof/kafka-events.txt`](proof/kafka-events.txt) |
| HPA, quotas, PDB, load test | [`templates/hpa.yaml`](helm/website-chart/templates/hpa.yaml), [`scripts/load-test.sh`](scripts/load-test.sh) | [`proof/hpa-scaling-user1.txt`](proof/hpa-scaling-user1.txt), [`screenshots/06-07`](screenshots/) |
| Prometheus/Grafana | [`k8s-infra/prometheus-values.yaml`](k8s-infra/prometheus-values.yaml) | [`screenshots/05-07`](screenshots/) |
| Kafka events | [`kafka/`](kafka), [`app/app.py`](app/app.py) | [`proof/kafka-events.txt`](proof/kafka-events.txt) |

`user2`/`user3` run the identical chart (same HPA, same everything) -
deployed state is in `proof/kubectl-get-all.txt`, full load-test capture
was only done once on `user1` to avoid three near-identical 10-minute runs.

## Architecture

4 EC2 instances, one VPC, one k3s cluster:

| Node | Type | Public IP | Private IP | Role |
|---|---|---|---|---|
| master | t3.medium | 3.95.157.224 | 172.31.82.47 | control-plane, nginx-ingress, cert-manager, tenant pods |
| worker | t3.small | 44.204.45.68 | 172.31.89.104 | tenant pods |
| node3 | t3.small | 3.86.224.50 | 172.31.80.88 | Kafka (docker-compose) + k3s worker |
| node4 | t3.small | 44.206.231.48 | 172.31.90.70 | Prometheus + Grafana only (tainted) |

Monitoring got its own node after it once knocked the apiserver over by
eating the control plane's CPU - details in `issues.md` (not committed, see below).

## Repo layout

```
app/                  Flask app, publishes WebsiteCreated on startup
helm/website-chart/   Deployment, Service, Ingress+TLS, HPA, PDB, ResourceQuota, NetworkPolicy
helm/values-user*.yaml  per-tenant overrides
k8s-infra/            cert-manager ClusterIssuer, Prometheus values
kafka/                docker-compose + producer.py / consumer.py
scripts/              add-tenant.sh, load-test.sh
.github/workflows/    CI/CD
```

## Cluster setup

```bash
# master
curl -sfL https://get.k3s.io | sh -s - --node-ip=<master-private-ip> --tls-san=<master-public-ip>

# workers
curl -sfL https://get.k3s.io | K3S_URL=https://<master-private-ip>:6443 K3S_TOKEN=<token> sh -s -
# monitoring node, label + taint so only monitoring lands here
curl -sfL https://get.k3s.io | K3S_URL=https://<master-private-ip>:6443 K3S_TOKEN=<token> sh -s - \
  --node-label=role=monitoring --node-taint=dedicated=monitoring:NoSchedule

# ingress (nginx - Traefik's ACME solver gave unresolved 502s here)
helm install ingress-nginx ingress-nginx/ingress-nginx -n ingress-nginx --create-namespace

# cert-manager
helm install cert-manager jetstack/cert-manager -n cert-manager --create-namespace --set crds.enabled=true
kubectl apply -f k8s-infra/cluster-issuer.yaml

# metrics-server ships with k3s already

# Prometheus + Grafana, pinned to the monitoring node
helm install monitoring prometheus-community/kube-prometheus-stack \
  -n monitoring --create-namespace -f k8s-infra/prometheus-values.yaml
```

## Deploying the 3 tenants

```bash
helm upgrade --install user1-website ./helm/website-chart -f helm/values-user1.yaml --namespace user1 --create-namespace
helm upgrade --install user2-website ./helm/website-chart -f helm/values-user2.yaml --namespace user2 --create-namespace
helm upgrade --install user3-website ./helm/website-chart -f helm/values-user3.yaml --namespace user3 --create-namespace

kubectl get all,hpa,pdb,resourcequota,networkpolicy -n user1
```

```bash
curl https://user1.3.95.157.224.nip.io/
```

`*.<ip>.nip.io` resolves any subdomain to the IP embedded in it, so each
tenant gets a real hostname without owning a domain, and cert-manager can
run a real ACME HTTP-01 challenge against it.

## Dynamic domain mapping

Each tenant is its own Helm release of the same chart, parameterized by
`values-<tenant>.yaml`. `scripts/add-tenant.sh <name> <domain>` writes a
new values file and runs `helm upgrade --install` for just that release -
new namespace, Deployment, Service, Ingress (TLS auto-issued), nothing
else touched. N tenants is N independent releases.

## Isolation per tenant

- One namespace per tenant.
- NetworkPolicy: only the ingress controller and same-namespace pods can reach a tenant's pods.
- ResourceQuota: 10 pods, 1 CPU / 1Gi requested, 2 CPU / 2Gi limit.
- `/readyz` and `/healthz` gate traffic and restarts.
- PDB `minAvailable: 1` (allows zero disruptions at the idle floor of 1 replica - normal PDB behavior, not a bug).

## Scaling

HPA: 50% CPU / 70% memory target, 1-5 replicas (`hpa.yaml`). Requests
100m/150Mi, limits 300m/250Mi - the memory floor matters since gunicorn's
idle footprint alone can trip a too-tight memory target.

Load test: run a `curlimages/curl` pod *inside* the tenant's namespace
(NetworkPolicy blocks it from anywhere else) and hammer `/load`. Full
steps and output in [`scripts/load-test.sh`](scripts/load-test.sh) and
[`proof/hpa-scaling-user1.txt`](proof/hpa-scaling-user1.txt): CPU went
4% → 292% of target, 1→4→5 replicas inside 60s, scaled back down after
the HPA's 5-minute default stabilization window.

## CI/CD (`.github/workflows/deploy.yml`)

Builds and pushes to GHCR, deploys all 3 tenants in parallel via Helm,
checks rollout status, rolls back with `helm rollback` on failure, and
publishes `DeploymentSucceeded`/`DeploymentRolledBack` to Kafka. Runs on
a self-hosted runner on the k3s master since GitHub-hosted runners can't
reach the private cluster or Kafka broker. One secret needed:
`KAFKA_BROKER`.

To trigger a real rollback: push a build with a failing `/readyz` -
verified end to end, see [`proof/kafka-events.txt`](proof/kafka-events.txt)
and [run 47684298856](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions/runs/47684298856).

## Kafka

Standalone broker (KRaft mode) on node3 via docker-compose, separate from
k3s's scheduler.

```bash
cd kafka
cp .env.example .env   # set ADVERTISED_HOST/EXTERNAL_HOST
docker compose up -d
python3 consumer.py --broker <node3-private-ip>:9092 --topic website-events
```

`ADVERTISED_HOST` has to be set or Kafka tells clients to reconnect to
the literal hostname `kafka`, which only resolves inside the compose
network - breaks every external producer/consumer. Persist it in `.env`
so a reboot doesn't undo it.

## Observability

```bash
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
```

`admin`/`admin` (demo only). kube-prometheus-stack ships the standard
dashboards out of the box. "Kubernetes / Compute Resources / Namespace
(Pods)" gives per-tenant metrics - pick the namespace from its dropdown.

Pinned to the monitoring node via `nodeSelector`/`tolerations` in
`prometheus-values.yaml`.

## Issues faced

Hit the usual self-managed-k3s set of problems along the way: a couple of
node-level CPU/memory squeezes (burstable instances are small), a CI/CD
rollback gate that silently never fired because of two separate GitHub
Actions `if:` gotchas, a NetworkPolicy correctly blocking my own load-test
pod, a cert-manager issuance backoff, and a Kafka advertised-listener
default that broke external producers after a reboot. Full list with root
causes and fixes kept out of this README to keep it readable - ask and
I'll share it.

## Teardown

```bash
aws ec2 terminate-instances --instance-ids <master-id> <worker-id> <node3-id> <node4-id>
```
