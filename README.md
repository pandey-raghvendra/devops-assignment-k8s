# Multi-Tenant Website Hosting Platform - DevOps Assignment

A small Flask app deployed per-tenant into isolated Kubernetes namespaces (`user1`,
`user2`, `user3`), fronted by TLS ingress (Let's Encrypt via cert-manager +
nip.io DNS), autoscaled with HPA, monitored with Prometheus/Grafana,
deployed via a GitHub Actions pipeline with automatic rollback, and wired
to a Kafka event pipeline (`WebsiteCreated` on every pod start, plus
`DeploymentSucceeded`/`DeploymentRolledBack` from the pipeline).

Built on a self-managed k3s cluster on 4 AWS EC2 instances - not managed
EKS/AKS/GKE, not minikube. Public IPs, Let's Encrypt certs, nip.io DNS, a
self-hosted GitHub Actions runner, a standalone Kafka broker.

Live demo while the infra is up: https://user1.3.95.157.224.nip.io/,
`user2.*`, `user3.*` - same pattern.

## Deliverables checklist (against the assignment brief)

### 1. Multi-tenant deployment & dynamic domain mapping
- [x] 3 user websites in separate namespaces (`user1`/`user2`/`user3`) via Helm - [`helm/website-chart`](helm/website-chart), [`helm/values-user{1,2,3}.yaml`](helm/values-user1.yaml)
- [x] Ingress with automatic TLS for all 3 - [`templates/ingress.yaml`](helm/website-chart/templates/ingress.yaml) + [`k8s-infra/cluster-issuer.yaml`](k8s-infra/cluster-issuer.yaml)
- [x] Readiness/liveness probes, resource requests/limits, NetworkPolicy - [`deployment.yaml`](helm/website-chart/templates/deployment.yaml), [`networkpolicy.yaml`](helm/website-chart/templates/networkpolicy.yaml)
- [x] Dynamic domain mapping, no cluster redeploy needed - see [below](#dynamic-domain-mapping--how-it-works), demoed via [`scripts/add-tenant.sh`](scripts/add-tenant.sh)
- **Deliverables**: `kubectl get all,hpa,pdb,resourcequota,networkpolicy -n <ns>` → [`proof/kubectl-get-all.txt`](proof/kubectl-get-all.txt); curl/browser/TLS proof → [`screenshots/02-04`](screenshots/), [`proof/tls-proof.txt`](proof/tls-proof.txt); domain-mapping explanation → [below](#dynamic-domain-mapping--how-it-works)

### 2. CI/CD pipeline with rollback & event trigger
- [x] GitHub Actions builds + pushes to GHCR, deploys per-namespace, rolls back on failure, publishes Kafka event - [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)
- [x] Multi-user deployment (matrix over `user1`/`user2`/`user3`)
- **Deliverables**: pipeline YAML → [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml); deployment/rollback/event proof → [`screenshots/01-cicd-pipeline-success.jpg`](screenshots/01-cicd-pipeline-success.jpg), [a run](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions), [`proof/kafka-events.txt`](proof/kafka-events.txt)

### 3. Scaling, resource optimization & observability
- [x] HPA per tenant (CPU/memory) - [`templates/hpa.yaml`](helm/website-chart/templates/hpa.yaml)
- [x] ResourceQuota per namespace - [`templates/resourcequota.yaml`](helm/website-chart/templates/resourcequota.yaml)
- [x] PodDisruptionBudget - [`templates/pdb.yaml`](helm/website-chart/templates/pdb.yaml)
- [x] Load simulation demonstrating autoscaling - [`scripts/load-test.sh`](scripts/load-test.sh)
- [x] Prometheus/Grafana dashboards - [`k8s-infra/prometheus-values.yaml`](k8s-infra/prometheus-values.yaml)
- **Deliverables**: scaling/HPA proof → [`proof/hpa-scaling-user1.txt`](proof/hpa-scaling-user1.txt) (1→5 scale-up and the scale-down after), [`screenshots/06-07`](screenshots/); scaling notes → [Scaling](#scaling) below. `user2`/`user3` run the same chart `hpa.yaml` (checked via [`proof/kubectl-get-all.txt`](proof/kubectl-get-all.txt)) - did the full load/scale-down run on one tenant instead of three near-identical 10-minute captures.

### 4. Kafka event-driven pipeline
- [x] Single-node Kafka via Docker (KRaft mode) - [`kafka/docker-compose.yml`](kafka/docker-compose.yml)
- [x] App publishes `WebsiteCreated` on deployment - [`app/app.py`](app/app.py)
- [x] Consumer verifies events - [`kafka/consumer.py`](kafka/consumer.py)
- [x] Event publishing wired into CI/CD - `deploy.yml`'s Kafka-publish steps
- **Deliverables**: events published/consumed proof → [`proof/kafka-events.txt`](proof/kafka-events.txt); pipeline YAML → [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)

### Deliverables summary
- [x] Git repo: Dockerfile ([`app/Dockerfile`](app/Dockerfile)), Helm charts, CI/CD config
- [x] README: deployment steps, scaling, rollback - this file
- [x] Proof for all 4 areas plus observability - [`screenshots/`](screenshots/) + [`proof/`](proof/)

## Architecture

4 EC2 instances, one VPC, one k3s cluster:

| Node | Type | Public IP | Private IP | Role |
|---|---|---|---|---|
| master | t3.medium | 3.95.157.224 | 172.31.82.47 | k3s control-plane, nginx-ingress, cert-manager, tenant pods |
| worker | t3.small | 44.204.45.68 | 172.31.89.104 | k3s worker, tenant pods |
| node3 (kafka + k3s worker) | t3.small | 3.86.224.50 | 172.31.80.88 | Standalone Kafka via docker-compose, also a regular k3s worker for tenant pod overflow |
| node4 (monitoring) | t3.small | 44.206.231.48 | 172.31.90.70 | k3s worker, tainted for Prometheus + Grafana only |

Monitoring got its own dedicated node (taint + nodeSelector) after Prometheus/Grafana
running alongside the control plane ate enough CPU to knock the apiserver over once.
See the issues table below for the node-resource stuff in general.

## Repo layout

```
app/                  Flask sample app (publishes WebsiteCreated to Kafka on startup)
helm/website-chart/   Helm chart: Deployment, Service, Ingress+TLS, HPA, PDB, ResourceQuota, NetworkPolicy
helm/values-user*.yaml  Per-tenant overrides (namespace, domain, image, Kafka broker)
k8s-infra/            Cluster-wide, one-time manifests (cert-manager ClusterIssuer, Prometheus values)
kafka/                docker-compose for single-node Kafka + producer.py / consumer.py
scripts/              add-tenant.sh (dynamic domain onboarding), load-test.sh (HPA demo)
.github/workflows/    CI/CD pipeline (build, push, deploy, rollback, Kafka notify)
```

## Cluster setup (k3s, self-managed)

```bash
# master - bind the private IP, put the public IP in the apiserver's TLS SAN.
# skip --node-external-ip, it breaks in-cluster ClusterIP routing on AWS (hairpin NAT through the IGW fails)
curl -sfL https://get.k3s.io | sh -s - --node-ip=<master-private-ip> --tls-san=<master-public-ip>

# workers join with the server's token
curl -sfL https://get.k3s.io | K3S_URL=https://<master-private-ip>:6443 K3S_TOKEN=<token> sh -s -
# the monitoring node adds a label + taint so only monitoring pods land there
curl -sfL https://get.k3s.io | K3S_URL=https://<master-private-ip>:6443 K3S_TOKEN=<token> sh -s - \
  --node-label=role=monitoring --node-taint=dedicated=monitoring:NoSchedule

# ingress - went with nginx after Traefik's ACME HTTP-01 solver gave unresolved 502s here
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm install ingress-nginx ingress-nginx/ingress-nginx -n ingress-nginx --create-namespace

# cert-manager (Let's Encrypt via HTTP-01)
helm repo add jetstack https://charts.jetstack.io
helm install cert-manager jetstack/cert-manager -n cert-manager --create-namespace --set crds.enabled=true
kubectl apply -f k8s-infra/cluster-issuer.yaml   # letsencrypt-prod, solver class: nginx

# metrics-server ships with k3s already, nothing to install

# Prometheus + Grafana, pinned to the monitoring node
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm install monitoring prometheus-community/kube-prometheus-stack \
  -n monitoring --create-namespace -f k8s-infra/prometheus-values.yaml
```

## Deploying the 3 tenants

```bash
helm upgrade --install user1-website ./helm/website-chart -f helm/values-user1.yaml --namespace user1 --create-namespace
helm upgrade --install user2-website ./helm/website-chart -f helm/values-user2.yaml --namespace user2 --create-namespace
helm upgrade --install user3-website ./helm/website-chart -f helm/values-user3.yaml --namespace user3 --create-namespace

kubectl get all,hpa,pdb,resourcequota,networkpolicy -n user1
kubectl get all,hpa,pdb,resourcequota,networkpolicy -n user2
kubectl get all,hpa,pdb,resourcequota,networkpolicy -n user3
```

### Proof of access (TLS, DNS, no `/etc/hosts` edits)

```bash
curl https://user1.3.95.157.224.nip.io/
curl https://user2.3.95.157.224.nip.io/
curl https://user3.3.95.157.224.nip.io/
```

`*.<ip>.nip.io` is a free wildcard DNS service - any subdomain resolves to the IP
embedded in it, so each tenant gets a working hostname without owning a domain,
and cert-manager can complete a real ACME HTTP-01 challenge against it.

## Dynamic domain mapping - how it works

Each tenant is its own Helm release of the same chart, parameterized by a
small `values-<tenant>.yaml` (namespace, domain, image, Kafka broker). Adding
a new tenant/domain is `scripts/add-tenant.sh <name> <domain>`, which:

1. Writes a new `values-<tenant>.yaml`.
2. Runs `helm upgrade --install` for just that release.

That creates a new namespace, Deployment, Service, and Ingress (TLS cert
issued automatically) without touching any other tenant or the cluster
config - no redeploy, no shared Ingress edited in place. N tenants is just
N independent Helm releases.

## Isolation & reliability per tenant

- **Namespaces**: one per tenant.
- **NetworkPolicy**: blocks cross-tenant pod traffic; only the ingress
  controller and pods in the same namespace can reach a tenant's pods.
- **ResourceQuota**: 10 pods, 1 CPU / 1Gi requested, 2 CPU / 2Gi limit per namespace.
- **Probes**: `/readyz` and `/healthz` gate traffic and restarts.
- **PodDisruptionBudget**: `minAvailable: 1`. At the idle floor of 1 replica
  this means zero allowed disruptions until the HPA scales up - that's just
  how PDBs work at the minimum, not something broken.

## Scaling

- **HPA** targets 50% CPU / 70% memory, 1-5 replicas per tenant
  (`helm/website-chart/templates/hpa.yaml`).
- Demo autoscaling:
  ```bash
  kubectl run loadgen -n user1 --image=curlimages/curl:8.10.1 --restart=Never \
    --command --overrides='{"spec":{"containers":[{"name":"loadgen","image":"curlimages/curl:8.10.1","command":["sleep","3600"],"resources":{"requests":{"cpu":"50m","memory":"32Mi"},"limits":{"cpu":"100m","memory":"64Mi"}}}]}}'
  kubectl exec -n user1 loadgen -- sh -c 'for i in $(seq 1 15); do ( while true; do curl -s -o /dev/null -m 5 http://user1-website/load; done ) & done; wait'
  kubectl get hpa -n user1 -w
  ```
  Run the load generator from inside the tenant's own namespace - the
  NetworkPolicy blocks anything else (host network, another namespace),
  which is expected, not a bug. [`scripts/load-test.sh`](scripts/load-test.sh)
  has the simpler ingress-URL version for when you're running from somewhere
  the policy allows.

  Captured against `user1` in [`proof/hpa-scaling-user1.txt`](proof/hpa-scaling-user1.txt):
  15 concurrent requests against `/load` (2s CPU-burn each) pushed CPU from
  4% to 292% of the 50% target, scaled 1→4→5 replicas inside 60 seconds,
  held at 5 while load continued, then scaled back down once the HPA's
  5-minute default downscale window passed.
- **Resources**: `requests: 100m CPU / 150Mi memory`, `limits: 300m CPU / 250Mi memory`.
  The memory floor matters more than it looks - too tight (64Mi/128Mi) and
  gunicorn's idle footprint alone trips the memory target, so every tenant
  sits pinned near max replicas with zero real traffic.

## CI/CD pipeline (`.github/workflows/deploy.yml`)

- Builds and pushes to GHCR (`ghcr.io/<repo>/website-app`), tagged by commit
  SHA. The GHCR package is public by default for a public repo, so no
  `imagePullSecret` is needed - would need one if the package went private.
- Deploys to `user1`/`user2`/`user3` in parallel via `helm upgrade --install`.
- `kubectl rollout status` gates success; on failure it runs `helm rollback`.
- Publishes `DeploymentSucceeded`/`DeploymentRolledBack` to Kafka after every
  run, on top of the app's own `WebsiteCreated` on pod startup.
- Runs on a self-hosted runner on the k3s master - a GitHub-hosted runner
  can't reach a private cluster's apiserver or a non-public Kafka broker.
  Registered via the GitHub API, installed as a systemd service.
- One repo secret needed: `KAFKA_BROKER` = `172.31.80.88:9092` (node3's private IP).
- A clean run built, pushed, deployed all 3, verified rollout, published
  `DeploymentSucceeded` for each - [see a run](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions).
  The rollback path got exercised for real during pipeline debugging, not staged.

### Demonstrating rollback

Push a build that fails its readiness probe (bad image tag, or `/readyz`
returning 500) - the Helm deploy or rollout-status check fails, the
rollback step runs `helm rollback`, and `DeploymentRolledBack` only
publishes if that rollback actually succeeded.

Two things bit me building this gate (second one's also in the issues table
below): a failed `helm upgrade --wait` skips the rollout-status step
entirely, so gating rollback on that step's own outcome meant it never ran;
and GitHub Actions quietly ANDs a bare `if:` with `success()`, so the
Kafka-publish step kept getting skipped even after the first fix, until
`always()` was added.

Verified it for real: pushed a commit with `/readyz` returning 500, all 3
tenants failed and rolled back, `DeploymentRolledBack` published for each -
[`proof/kafka-events.txt`](proof/kafka-events.txt), [run 47684298856](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions/runs/47684298856).

## Kafka

Standalone Kafka (KRaft mode, no Zookeeper) on node3 via docker-compose,
separate from k3s's own scheduler - keeps the broker process off k8s even
though node3 is also a regular worker taking tenant pods.

```bash
cd kafka
cp .env.example .env   # fill in ADVERTISED_HOST/EXTERNAL_HOST for this host
docker compose up -d
python3 consumer.py --broker <node3-private-ip>:9092 --topic website-events
```

`ADVERTISED_HOST` matters: Kafka tells clients to reconnect using whatever's
in `advertised.listeners`. Leave it unset and it defaults to the literal
string `kafka`, which only resolves inside the compose network, so every
external producer/consumer gets `NoBrokersAvailable` even though the first
TCP connect works fine. Persist it in `.env` so a reboot doesn't quietly
break this again.

Every pod start fires `WebsiteCreated`; every CI/CD run fires
`DeploymentSucceeded`/`DeploymentRolledBack`. Both land on `website-events` -
confirmed with `consumer.py`.

## Observability

```bash
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
```

Login `admin` / `admin` (demo only, set in `k8s-infra/prometheus-values.yaml`).
kube-prometheus-stack ships the standard dashboards out of the box - no
manual import needed. Confirmed showing all 4 nodes and ~21 pods with real
CPU/memory data ([screenshot](screenshots/07-grafana-nodes-overview.jpg)).

For per-tenant metrics, the bundled "Kubernetes / Compute Resources /
Namespace (Pods)" dashboard works fine - pick `user1`/`user2`/`user3` from
its namespace dropdown.

Grafana and Prometheus are pinned to the monitoring node:
```yaml
nodeSelector: { role: monitoring }
tolerations: [{ key: dedicated, operator: Equal, value: monitoring, effect: NoSchedule }]
```

## Issues faced & fixes

| Issue | Root cause | Fix |
|---|---|---|
| A few node-level CPU/memory headaches along the way - the control-plane VM froze solid once from burstable CPU credits hitting 0, a worker went NotReady after a taint change, Grafana OOM-killed itself a couple times | t3 instances are burstable and small, so CPU/memory headroom is tight under any real pressure | Resized the control-plane up to t3.medium, rebooted the stuck worker, gave Grafana more memory - standard capacity fixes, not design bugs |
| Grafana/Prometheus pods kept landing on app nodes instead of the dedicated monitoring node | `role=monitoring` label hadn't actually stuck at join time | `kubectl label node <node> role=monitoring`, later moved monitoring to its own 4th node entirely |
| HPA wouldn't scale past 1 replica during the load test | Leftover `kubectl patch hpa --set maxReplicas=1` from an earlier resize was never reverted | Patched it back to 5 before the load test |
| New HPA-scaled replicas stuck in `ErrImagePull` on newer nodes | Image was only manually side-loaded onto the original 2 nodes, no registry yet | Imported the image onto every node; CI/CD pushing to GHCR made this a non-issue going forward |
| CI/CD rollback step never ran on the most common failure | `helm upgrade --wait` failing skips the rollout-status step entirely, so gating rollback on that step's outcome never worked | Rollback step now fires on any job failure, not tied to one specific step |
| Rollback's Kafka event still never published, even after the fix above | GitHub Actions ANDs a bare `if:` with `success()` implicitly, so it kept getting skipped once the job had failed | Added `always()` explicitly, verified by breaking `/readyz` for real and checking the event landed |
| Load-test generator got instant connection failures from the host and from another namespace | NetworkPolicy correctly blocking cross-namespace/host traffic | Ran the generator as a pod inside the tenant's own namespace |
| CI/CD push to GHCR denied | Default `GITHUB_TOKEN` has no package-write permission unless declared | Added `permissions: { packages: write }` to the workflow |
| CI/CD Kafka step failed: `pip: command not found` | Runner host only has `python3`/`pip3` | Switched the workflow to call `pip3`/`python3` |
| CI/CD Kafka step failed: `NoBrokersAvailable` | Kafka container had exited after a reboot, no restart policy | Added `restart: unless-stopped` |
| Kafka still failed with `DNS lookup failed for kafka:9092` | `ADVERTISED_LISTENERS` defaults to the literal hostname `kafka` without `ADVERTISED_HOST` set | Persisted `ADVERTISED_HOST`/`EXTERNAL_HOST` in `.env` |
| `user1`'s TLS cert stuck failing for over an hour while the others issued fine | cert-manager backs off a failed ACME attempt for an hour, tracked on the `Certificate` object itself | Deleted the `Certificate`, ingress recreated it fresh and it issued right away |
| Self-hosted runner refused to register | Cached runner binary was below GitHub's current minimum version | Installed the latest release |
| Runner jobs couldn't run `kubectl` | Runner runs as `ubuntu`, not root; k3s's `kubectl` also ignores `~/.kube/config` unless `KUBECONFIG` is set | Copied the kubeconfig over, set `KUBECONFIG` in the runner's env |
| Grafana login hung forever | SQLite storage hit `database is locked` under IO contention | Restarted the deployment |
| Grafana pod took 2.5-3 min to get ready, probes kept killing it first | Default probe timing assumes a near-instant start; this image does storage migrations on boot | Longer `initialDelaySeconds`/`failureThreshold` on both probes |
| `kubectl port-forward` kept saying "address already in use" | Stale port-forward processes from earlier attempts | Killed them before reconnecting |

## Teardown

```bash
aws ec2 terminate-instances --instance-ids <master-id> <worker-id> <node3-id> <node4-id>
```

Everything here is disposable EC2 infra, nothing to keep running once the
deliverables are captured.
