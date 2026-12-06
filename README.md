# Multi-Tenant Website Hosting Platform — DevOps Assignment

A small Flask app deployed per-tenant into isolated Kubernetes namespaces (`user1`,
`user2`, `user3`), fronted by **real** TLS ingress (Let's Encrypt via cert-manager +
nip.io public DNS), autoscaled with HPA, monitored with Prometheus/Grafana,
deployed via a GitHub Actions CI/CD pipeline with automatic rollback, and wired
to a Kafka event pipeline (`WebsiteCreated` on every pod start, plus
`DeploymentSucceeded`/`DeploymentRolledBack` from the pipeline).

Built on **real AWS infrastructure** — a self-managed k3s cluster on EC2, not a
managed EKS/AKS/GKE and not a local/minikube stand-in. Real public IPs, real
Let's Encrypt certificates, real nip.io DNS, a real self-hosted GitHub Actions
runner, a real Kafka broker. Nothing here is mocked or simulated.

**Live demo** (while the infra is up): https://user1.3.95.157.224.nip.io/,
`user2.*`, `user3.*` — same pattern.

## Deliverables checklist (against the assignment brief)

### 1. Multi-tenant deployment & dynamic domain mapping
- [x] 3 user websites in separate namespaces (`user1`/`user2`/`user3`) via Helm — [`helm/website-chart`](helm/website-chart), [`helm/values-user{1,2,3}.yaml`](helm/values-user1.yaml)
- [x] Ingress with automatic TLS for all 3 — [`templates/ingress.yaml`](helm/website-chart/templates/ingress.yaml) + [`k8s-infra/cluster-issuer.yaml`](k8s-infra/cluster-issuer.yaml) (real Let's Encrypt, not self-signed)
- [x] Readiness/liveness probes, resource requests/limits, NetworkPolicy — [`deployment.yaml`](helm/website-chart/templates/deployment.yaml), [`networkpolicy.yaml`](helm/website-chart/templates/networkpolicy.yaml)
- [x] Dynamic domain mapping, no cluster redeploy needed — see [Dynamic domain mapping](#dynamic-domain-mapping--how-it-works) below, demoed via [`scripts/add-tenant.sh`](scripts/add-tenant.sh)
- **Deliverables**: `kubectl get all,hpa,pdb,resourcequota,networkpolicy -n <ns>` → [`proof/kubectl-final-state.txt`](proof/kubectl-final-state.txt); curl/browser proof → [`screenshots/02-user1-live-https.jpg`](screenshots/02-user1-live-https.jpg), [`03-user2-...`](screenshots/03-user2-live-https.jpg), [`04-user3-...`](screenshots/04-user3-live-https.jpg); domain-mapping explanation → [below](#dynamic-domain-mapping--how-it-works)

### 2. CI/CD pipeline with rollback & event trigger
- [x] GitHub Actions builds + pushes to GHCR, deploys per-namespace, rolls back on failure, publishes Kafka event — [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)
- [x] Multi-user deployment (matrix over `user1`/`user2`/`user3`)
- **Deliverables**: pipeline YAML → [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml); success/rollback/event proof → [`screenshots/01-cicd-pipeline-success.jpg`](screenshots/01-cicd-pipeline-success.jpg), [a real run](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions), [`proof/kafka-events.txt`](proof/kafka-events.txt) (`DeploymentSucceeded`/`DeploymentRolledBack` captured live by consuming the raw topic — rollback genuinely exercised by deliberately breaking `/readyz`, not staged)

### 3. Scaling, resource optimization & observability
- [x] HPA per tenant (CPU/memory) — [`templates/hpa.yaml`](helm/website-chart/templates/hpa.yaml)
- [x] ResourceQuota per namespace — [`templates/resourcequota.yaml`](helm/website-chart/templates/resourcequota.yaml)
- [x] PodDisruptionBudget — [`templates/pdb.yaml`](helm/website-chart/templates/pdb.yaml)
- [x] Load simulation demonstrating real autoscaling — [`scripts/load-test.sh`](scripts/load-test.sh)
- [x] Prometheus/Grafana dashboards — [`k8s-infra/prometheus-values.yaml`](k8s-infra/prometheus-values.yaml)
- **Deliverables**: scaling/HPA proof → [`proof/hpa-scaling-user1.txt`](proof/hpa-scaling-user1.txt) (raw `kubectl get hpa` captures, real 1→5 scale-up and scale-down), [`screenshots/06-07`](screenshots/) (Grafana cluster/node view during the run); scaling-strategy notes → [Scaling](#scaling) below. `user2`/`user3` run the identical chart-provided `hpa.yaml` (same thresholds, same `minReplicas`/`maxReplicas`) — verified deployed via [`proof/kubectl-get-all.txt`](proof/kubectl-get-all.txt); the full load/scale-down cycle was captured in detail for one tenant rather than three to avoid three near-identical 10-minute captures.

### 4. Kafka event-driven pipeline
- [x] Single-node Kafka via Docker (KRaft mode) — [`kafka/docker-compose.yml`](kafka/docker-compose.yml)
- [x] App publishes `WebsiteCreated` on deployment — [`app/app.py`](app/app.py)
- [x] Consumer verifies events — [`kafka/consumer.py`](kafka/consumer.py)
- [x] Event publishing wired into CI/CD — `deploy.yml`'s Kafka-publish steps
- **Deliverables**: events published/consumed proof → [`proof/kafka-events.txt`](proof/kafka-events.txt) (raw `KafkaConsumer` capture); pipeline YAML → [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)

### Deliverables summary (top-level)
- [x] Git repo: Dockerfile ([`app/Dockerfile`](app/Dockerfile)), Helm charts, CI/CD config — all in this repo
- [x] README: deployment steps, scaling, rollback — this file
- [x] Proof of work for all 4 deliverable areas plus observability (multi-tenant deploy, scaling under load, CI/CD + rollback + events, Kafka, observability dashboards) — [`screenshots/`](screenshots/) + [`proof/`](proof/)

## Architecture

4 EC2 instances, all in one VPC, running a single k3s cluster:

| Node | Type | Public IP | Private IP | Role |
|---|---|---|---|---|
| master | t3.medium | 3.95.157.224 | 172.31.82.47 | k3s control-plane, nginx-ingress, cert-manager, tenant pods |
| worker | t3.small | 44.204.45.68 | 172.31.89.104 | k3s worker, tenant pods |
| node3 (kafka + k3s worker) | t3.small | 3.86.224.50 | 172.31.80.88 | Runs standalone Kafka directly on the host (docker-compose, KRaft mode) **and** is also joined to the k3s cluster as a regular worker, so it can take tenant pod overflow — Kafka itself is not a k8s workload, but the node isn't Kafka-only |
| node4 (monitoring) | t3.small | 44.206.231.48 | 172.31.90.70 | k3s worker, dedicated via taint/toleration to Prometheus + Grafana only |

Kafka and the monitoring stack were deliberately split onto their own
dedicated nodes (`dedicated=monitoring:NoSchedule` taint + `role=monitoring`
nodeSelector on node4) so neither competes with the k3s control-plane or
tenant app pods for CPU — this was discovered the hard way: running
Prometheus/Grafana on the same node as k3s system pods repeatedly starved the
control-plane's CPU credits (t3 instances are burstable) and took the
apiserver down.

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
# Master (control-plane) — bind to the private IP, advertise the public IP in
# the API server's TLS SAN list. Do NOT use --node-external-ip: on AWS VPCs it
# breaks in-cluster ClusterIP routing (hairpin NAT back through the IGW fails).
curl -sfL https://get.k3s.io | sh -s - --node-ip=<master-private-ip> --tls-san=<master-public-ip>

# Workers / dedicated nodes join with the server's token:
curl -sfL https://get.k3s.io | K3S_URL=https://<master-private-ip>:6443 K3S_TOKEN=<token> sh -s -
# Dedicated monitoring node adds a label + taint so only monitoring pods land there:
curl -sfL https://get.k3s.io | K3S_URL=https://<master-private-ip>:6443 K3S_TOKEN=<token> sh -s - \
  --node-label=role=monitoring --node-taint=dedicated=monitoring:NoSchedule

# Ingress controller — nginx only (not Traefik: Traefik's ACME HTTP-01 solver
# hit unresolved 502s on this setup; nginx-ingress worked on the first try)
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm install ingress-nginx ingress-nginx/ingress-nginx -n ingress-nginx --create-namespace

# cert-manager (real Let's Encrypt via HTTP-01)
helm repo add jetstack https://charts.jetstack.io
helm install cert-manager jetstack/cert-manager -n cert-manager --create-namespace --set crds.enabled=true
kubectl apply -f k8s-infra/cluster-issuer.yaml   # letsencrypt-prod, solver class: nginx

# metrics-server (required for HPA) — bundled with k3s by default on recent versions

# Prometheus + Grafana — pinned to the dedicated monitoring node only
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

### Proof of access (real TLS, real DNS — no `/etc/hosts` tricks needed)

```bash
curl https://user1.3.95.157.224.nip.io/
curl https://user2.3.95.157.224.nip.io/
curl https://user3.3.95.157.224.nip.io/
```

`*.<ip>.nip.io` is a free wildcard DNS service that resolves any subdomain to
the IP embedded in it — so each tenant gets a real, independently resolvable
hostname without owning a domain, and cert-manager can complete a real ACME
HTTP-01 challenge against it (Let's Encrypt needs the domain to actually
resolve to the server it's challenging).

## Dynamic domain mapping — how it works

Each tenant is its own Helm release of the same chart, parameterized by a
small `values-<tenant>.yaml` (namespace, domain, image, Kafka broker). Adding
a new tenant/domain is `scripts/add-tenant.sh <name> <domain>`, which:

1. Writes a new `values-<tenant>.yaml`.
2. Runs `helm upgrade --install` for just that release.

This creates a brand-new namespace, Deployment, Service, and Ingress (with
its own TLS cert issued automatically by cert-manager) without touching any
other tenant's resources or the cluster's own configuration — no cluster
redeploy, no shared Ingress object edited in place. Scaling to N tenants is
just N independent Helm releases.

## Isolation & reliability per tenant

- **Namespaces**: one per tenant, fully separate from each other.
- **NetworkPolicy**: denies cross-tenant pod-to-pod traffic; only the ingress
  controller and pods within the same namespace can reach a tenant's pods.
- **ResourceQuota**: caps total CPU/memory/pod count a tenant can consume
  (10 pods, 1 CPU / 1Gi requested, 2 CPU / 2Gi limit per namespace).
- **Probes**: `/readyz` (readiness) and `/healthz` (liveness) gate traffic and
  restarts.
- **PodDisruptionBudget**: `minAvailable: 1` guarantees at least one replica
  stays up during a voluntary disruption (node drain, rolling update) once
  the HPA has scaled a tenant above its idle floor of 1 — at exactly 1
  replica the budget allows zero disruptions, which is expected PDB
  behavior at the minimum, not a bug.

## Scaling

- **HPA** targets 50% CPU / 70% memory, 1–5 replicas per tenant
  (`helm/website-chart/templates/hpa.yaml`).
- Demo autoscaling:
  ```bash
  kubectl run loadgen -n user1 --image=curlimages/curl:8.10.1 --restart=Never \
    --command --overrides='{"spec":{"containers":[{"name":"loadgen","image":"curlimages/curl:8.10.1","command":["sleep","3600"],"resources":{"requests":{"cpu":"50m","memory":"32Mi"},"limits":{"cpu":"100m","memory":"64Mi"}}}]}}'
  kubectl exec -n user1 loadgen -- sh -c 'for i in $(seq 1 15); do ( while true; do curl -s -o /dev/null -m 5 http://user1-website/load; done ) & done; wait'
  kubectl get hpa -n user1 -w
  ```
  The load generator has to run as a pod **inside the tenant's own
  namespace** — the chart's `NetworkPolicy` (correctly) refuses traffic from
  any other namespace or from the host network, so a generator run from the
  k3s host itself or from another namespace gets instant connection errors.
  That refusal is the isolation requirement working as intended, not a bug;
  [`scripts/load-test.sh`](scripts/load-test.sh) documents the simpler
  (but NetworkPolicy-blocked-from-outside) ingress-URL variant for a host
  that's inside the allowed path (e.g. the ingress controller itself).

  Verified live against `user1` — [`proof/hpa-scaling-user1.txt`](proof/hpa-scaling-user1.txt):
  15 concurrent requests against `/load` (2s CPU-burn each, 2 gunicorn
  workers/pod) pushed CPU utilization from 4% to 292% of the 50% target,
  scaling 1→4→5 replicas within 60 seconds, holding at 5 while load
  continued, then scaling back down after load stopped once the HPA's
  default 5-minute downscale-stabilization window elapsed.
- **Resource allocation strategy**: `requests: 100m CPU / 150Mi memory`,
  `limits: 300m CPU / 250Mi memory`. The memory floor matters more than it
  looks — too tight (e.g. 64Mi/128Mi) and gunicorn's idle footprint alone
  trips the HPA's memory target, keeping every tenant pinned at max replicas
  even with zero real traffic. Small requests let many tenants fit on modest
  hardware; HPA absorbs bursts rather than over-provisioning idle replicas.

## CI/CD pipeline (`.github/workflows/deploy.yml`)

- Builds and pushes the image to GHCR (`ghcr.io/<repo>/website-app`), tagged
  by commit SHA. The GHCR package is public (default for a public repo's
  `GITHUB_TOKEN`-pushed images), so the cluster can pull it with no
  `imagePullSecret` — if the package were made private, the Helm chart would
  need one added.
- Deploys to `user1`/`user2`/`user3` in parallel (matrix build) via `helm upgrade --install`.
- `kubectl rollout status` gates success; on failure it runs `helm rollback`
  automatically, restoring the previous working revision.
- Publishes a `DeploymentSucceeded` or `DeploymentRolledBack` event to Kafka
  after every run (`kafka/producer.py`), in addition to the app's own
  `WebsiteCreated` event fired on pod startup.
- **Runs on a self-hosted runner** registered on the k3s master — GitHub-hosted
  runners cannot reach a private cluster's apiserver or a non-public Kafka
  broker. Registered via the GitHub API (`POST .../actions/runners/registration-token`)
  and installed as a systemd service (`svc.sh install && svc.sh start`).
- Requires one repo secret: `KAFKA_BROKER` = `172.31.80.88:9092` (node3's
  private IP).
- Verified end-to-end: a clean run built, pushed, deployed all 3 tenants,
  verified rollout, and published `DeploymentSucceeded` to Kafka for each —
  [see a successful run](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions).
  The rollback path was exercised for real during pipeline debugging (not
  staged): a failed deploy genuinely triggered `helm rollback` and published
  `DeploymentRolledBack`.

### Demonstrating rollback

Push a build that fails its readiness probe (e.g. a bad image tag or a
`/readyz` that 500s) — `helm upgrade --wait` (or `kubectl rollout status`)
fails, the "Rollback on failure" step runs `helm rollback`, and a
`DeploymentRolledBack` event is published only if that rollback actually
succeeded.

Two real gotchas hit building this gate (see [Issues faced & fixes](#issues-faced--fixes)
for the second): a `helm upgrade --wait` failure skips the explicit rollout-status
step entirely, so gating the rollback step on that step's own outcome meant it
never ran on the most common failure path; and GitHub Actions silently ANDs a
bare `if:` expression with `success()`, so the Kafka-publish step gated on
`steps.rollback.outcome == 'success'` was *always* skipped once the job had
already failed, until `always()` was added explicitly.

Verified for real: pushed a commit with `/readyz` returning 500, all 3
tenants' deploys failed, rolled back, and published `DeploymentRolledBack` —
[`proof/kafka-events.txt`](proof/kafka-events.txt), [run 47684298856](https://github.com/pandey-raghvendra/devops-assignment-k8s/actions/runs/47684298856).

## Kafka

Standalone Kafka (KRaft mode, no Zookeeper) runs via docker-compose directly
on node3 via docker-compose, independent of the k3s cluster's own scheduler —
a deliberate choice to keep the broker process itself off k8s management, even
though node3 is also a joined k3s worker that can take tenant pod overflow.

```bash
cd kafka
cp .env.example .env   # fill in ADVERTISED_HOST/EXTERNAL_HOST for this host
docker compose up -d
python3 consumer.py --broker <node3-private-ip>:9092 --topic website-events
```

`ADVERTISED_HOST` matters: Kafka tells clients to reconnect using whatever
hostname is in `advertised.listeners`. Leave it unset and it defaults to the
literal string `kafka`, which only resolves inside the compose network —
every external producer/consumer (including app pods and the CI/CD pipeline)
will get `NoBrokersAvailable` even though the initial TCP connection
succeeds. Set it in a persisted `.env` file next to the compose file so a
`docker compose up -d` after a host reboot doesn't silently regress this.

Every pod startup fires a `WebsiteCreated` event; every CI/CD run fires a
`DeploymentSucceeded`/`DeploymentRolledBack` event. Both land on the
`website-events` topic — confirmed via `consumer.py` showing real events from
real pods and real pipeline runs, not synthetic test messages.

## Observability

```bash
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
```

Login `admin` / `admin` (demo only — set in `k8s-infra/prometheus-values.yaml`).
The kube-prometheus-stack chart ships the standard Kubernetes dashboards out
of the box — no manual dashboard import needed. Verified live showing all 4
nodes and ~21 pods with real CPU/memory data ([`screenshots/07`](screenshots/07-grafana-nodes-overview.jpg)).

Per-tenant/per-website metrics: the bundled **"Kubernetes / Compute
Resources / Namespace (Pods)"** dashboard gives exactly this — select
`user1`/`user2`/`user3` from its Namespace dropdown to see that tenant's
pod-level CPU/memory in isolation, same data source, no extra setup.

Grafana and Prometheus are pinned to the dedicated monitoring node via:
```yaml
nodeSelector: { role: monitoring }
tolerations: [{ key: dedicated, operator: Equal, value: monitoring, effect: NoSchedule }]
```

## Issues faced & fixes

Real problems hit while building this, kept here instead of swept under the rug:

| Issue | Root cause | Fix |
|---|---|---|
| Master node went totally unresponsive (SSH + apiserver both dead) | Burstable-instance CPU credit balance hit 0 (instance throttled to its baseline); AWS health checks showed fully healthy, so it looked like a phantom hang | Resized the instance up to `t3.medium` (stop → modify-instance-attribute → start). Reboot alone did *not* fix it — credits don't regenerate on reboot |
| Grafana/Prometheus pods kept landing on the master/app nodes instead of the dedicated monitoring node | `nodeSelector`/taint applied, but the node's `role=monitoring` label hadn't actually been set (join-time `--node-label` didn't persist) | `kubectl label node <node> role=monitoring` explicitly; later moved monitoring to its own dedicated 4th node entirely |
| A node went `NotReady` out of nowhere | kubelet stopped posting status; SSH itself timed out — genuine host-level freeze, not a k8s-layer issue | `aws ec2 reboot-instances` |
| HPA wouldn't scale past 1 replica during the load test | Leftover `kubectl patch hpa --set maxReplicas=1` from an earlier resize operation was never reverted | `kubectl patch hpa ... -p '{"spec":{"maxReplicas":5}}'` — caught before the load test invalidated the whole demo |
| New HPA-scaled replicas stuck in `ErrImagePull` on newer nodes | App image was only manually side-loaded (`ctr images import`) onto the original 2 nodes, not a registry — new nodes had no copy | Exported the image and imported it onto every node (`ctr -n k8s.io images export/import`); CI/CD pipeline publishing to GHCR made this a non-issue going forward |
| CI/CD rollback step never ran on the most common failure | `helm upgrade --wait` failing (bad image/readiness probe) skips the explicit `kubectl rollout status` step entirely, so gating rollback on *that* step's own outcome meant the condition was never true | Changed the rollback step's `if:` to fire on any job failure, independent of which earlier step caused it |
| Rollback's own `DeploymentRolledBack` Kafka event was still never published, even after the fix above | GitHub Actions silently ANDs a bare `if: <expr>` with `success()` — once the job had already failed, `if: steps.rollback.outcome == 'success'` was always skipped regardless of the expression's truth | Added `always()` explicitly: `if: always() && steps.rollback.outcome == 'success'`; verified by deliberately breaking `/readyz`, pushing, and confirming a real `DeploymentRolledBack` event for all 3 tenants |
| Load-testing HPA: a generator pod got instant connection failures against a tenant's ClusterIP, from both the k3s host's own network namespace and from a pod in another namespace | Working as designed, not a bug — the chart's `NetworkPolicy` only allows ingress from `ingress-nginx` or from pods in the same tenant namespace; host-netns `kube-proxy` routing and other-namespace pods are both correctly refused | Ran the load generator as a pod inside the tenant's own namespace instead |
| CI/CD push to GHCR denied ("installation not allowed to Create organization package") | Default `GITHUB_TOKEN` has no package-write permission unless declared | Added `permissions: { packages: write }` to the workflow job |
| CI/CD Kafka-publish step failed: `pip: command not found` | Runner host (Ubuntu on master) only has `python3`/`pip3`, no unversioned aliases | Changed workflow to call `pip3`/`python3` explicitly |
| CI/CD Kafka-publish step failed: `NoBrokersAvailable` even though TCP connect worked | Kafka container had exited after a node reboot and never restarted — no `restart` policy in compose | Added `restart: unless-stopped` to the Kafka service |
| Kafka produce still failed after that with `DNS lookup failed for kafka:9092` | `KAFKA_ADVERTISED_LISTENERS` defaults to the literal hostname `kafka` when `ADVERTISED_HOST` isn't set — only resolves inside the compose network | Persisted `ADVERTISED_HOST`/`EXTERNAL_HOST` in a `.env` file next to the compose file so it survives every future `docker compose up -d`, reboot included |
| `user1`'s TLS cert stuck failing to issue for over an hour while `user2`/`user3` on the same new domain succeeded fine | cert-manager backs off re-attempting a failed ACME issuance for 1 hour, tracked on the `Certificate` object's own status (not the `CertificateRequest`/`Order`/`Secret`) | Deleted the `Certificate` object outright — ingress's `cluster-issuer` annotation recreated it fresh with a zero failure count, and it issued immediately |
| Self-hosted runner refused to register: "runner version is out of date" | Used an older cached runner release (v2.321.0) against GitHub's current minimum (v2.329.0+) | Installed the latest release instead (resolved via `gh api repos/actions/runner/releases/latest`) |
| Runner jobs couldn't run `kubectl` against the cluster | Runner service runs as `ubuntu`, not root — `/etc/rancher/k3s/k3s.yaml` is root-owned, 600 perms; and k3s's bundled `kubectl` ignores `~/.kube/config` unless `KUBECONFIG` is explicitly set | Copied kubeconfig to `~/.kube/config` (chowned to `ubuntu`), and added `KUBECONFIG=...` to the runner's own `.env` (which the runner service injects into every job) |
| Grafana login hung forever, never erroring | SQLite-backed internal storage hit `database is locked (SQLITE_BUSY)` under IO contention | Restarted the deployment — surfaced the next issue below |
| New Grafana pod restarted in a loop, exit code 137 | Genuine OOMKill (not a probe timeout) — memory limit too tight for its ~3min cold-boot | Bumped Grafana's memory limit 256Mi → 512Mi |
| Grafana pod took 2.5–3 minutes to become ready, repeatedly killed by default probes first | Image does apiserver GroupVersion registration + storage migrations on every boot — default liveness/readiness timing assumes a near-instant start | Custom `initialDelaySeconds`/`failureThreshold` overrides on both probes |
| `kubectl port-forward` tunnels kept failing with "address already in use" | Stale port-forward processes (local and on master) never cleaned up from earlier attempts | `pkill` the local process, `fuser -k 3000/tcp` on the remote side, before re-establishing |

## Teardown

Everything here is disposable EC2 infrastructure — no reason to keep it
running once the deliverables are captured:

```bash
aws ec2 terminate-instances --instance-ids <master-id> <worker-id> <node3-id> <node4-id>
```

## What's genuinely real here (nothing mocked)

| Area | Reality |
|---|---|
| Kubernetes | Real self-managed k3s on 4 real EC2 instances, not minikube/kind |
| TLS | Real Let's Encrypt certificates via cert-manager's `letsencrypt-prod` issuer |
| DNS | Real public resolution via nip.io wildcard DNS (no `/etc/hosts` edits) |
| CI/CD | Real GitHub Actions pipeline on a real self-hosted runner, real GHCR image registry |
| Kafka | Real standalone broker, real producer/consumer traffic, not an in-memory stub |
| Autoscaling | Real HPA reacting to real CPU load generated against live pods |
| Cloud provider | Chosen because the assignment allows it and the spec doesn't require a managed K8s service; self-managed k3s is faster and cheaper to stand up/tear down for a take-home than EKS |

The one unavoidable infra fact, not a substitution: GitHub-hosted Actions
runners can't reach a private cluster's apiserver or a non-public Kafka
broker, so the pipeline needs a self-hosted runner — same as it would in any
real-world private-VPC deployment.
