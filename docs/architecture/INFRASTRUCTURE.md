# ComixLab — Infrastructure and Operations Plan

**Version:** 2.1 · Live Dev Baseline · 25 December 2026

## 1. Environments and Resource Groups (2-RG Strategy)

To keep complexity and cost near zero during the first 5–6 months, ComixLab uses **two Azure Resource Groups**, with **only `dev` provisioned initially**:

| Environment | Resource Group | Status (Months 1–6) | Purpose |
| --- | --- | --- | --- |
| `dev` | `rg-comixlab-dev` | **Active ($0 target)** | Shared dev/test environment, 0–1 replicas, private via Cloudflare Access |
| `prod` | `rg-comixlab-prod` | **Not provisioned yet** | Commercial launch (gated behind Launch Checklist; separate paid subscription) |

*(OpenTofu modules are environment-agnostic, so adding `staging` later requires only one new folder under `environments/`.)*

### Regional Placement (`dev`)

- **Data Layer (`indiasouthcentral`):** Resource Group (`rg-comixlab-dev`), OpenTofu remote state (`stcxltfstate`), Storage Account + 6 Azure Storage Queues (`stcxlqueuesdev`), Key Vault (`kv-cxl-dev`), and PostgreSQL Flexible Server (`psql-comixlab-dev`).
- **Stateless Compute & Observability (`uaenorth`):** Log Analytics (`law-comixlab-cae-uaenorth-dev`), Container Apps Environment (`cae-comixlab-dev`), API Container App (`ca-comixlab-api-dev`), and KEDA Queue-triggered Media Worker Job (`caj-comixlab-worker-media-dev`). `indiasouthcentral` does not support `Microsoft.App/managedEnvironments`, and `cae-comixlab-dev` is provisioned via `Azure/azapi` (`Microsoft.App/managedEnvironments@2026-07-01`) with `environmentMode = "WorkloadProfiles"` and a serverless `Consumption` profile so Container App Jobs work instead of Express mode.

## 2. Naming Conventions

**Pattern:** `<prefix>-comixlab-<component>-<env>` (use short code `cxl` only where Azure or Cloudflare enforce strict character limits, such as Storage Accounts and Key Vaults). All lowercase, hyphens only (except Azure Storage Accounts, which are lowercase alphanumeric only).

| Resource | Pattern | Dev Example |
| --- | --- | --- |
| Resource Group | `rg-comixlab-<env>` | `rg-comixlab-dev` |
| Container Apps Environment | `cae-comixlab-<env>` | `cae-comixlab-dev` |
| Container App (API) | `ca-comixlab-api-<env>` | `ca-comixlab-api-dev` |
| Container App Job (Workers) | `caj-comixlab-worker-<pool>-<env>` | `caj-comixlab-worker-media-dev` |
| PostgreSQL Server | `psql-comixlab-<env>` | `psql-comixlab-dev` |
| Key Vault | `kv-cxl-<env>` | `kv-cxl-dev` |
| Azure Storage (Queues/State) | `stcxl<purpose><env>` | `stcxltfstate`, `stcxlqueuesdev` |
| Cloudflare R2 Bucket | `cxl-<purpose>-<env>` | `cxl-source-videos-dev` |
| Queue / Stage Name | `comixlab.<pool>.<stage>` | `comixlab.ai.transcribe` |
| Container Image | `ghcr.io/comixlab/comixlab-<service>` | `ghcr.io/comixlab/comixlab-api` |
| Environment Variable | `COMIXLAB_<MODULE>_<KEY>` | `COMIXLAB_MEDIA_MAX_UPLOAD_MB` |

## 3. $0 Dev Stack (Azure Student + Cloudflare + GitHub)

| Component | Service and Sizing | Est. Monthly Cost | Notes |
| --- | --- | --- | --- |
| **API** | Azure Container App (`uaenorth`, Consumption, `0–1` replicas, `0.25 vCPU / 0.5 GiB`) | **$0** | Shares 180k vCPU-s / 360k GiB-s / 2M req monthly free grant |
| **Workers (`media`, `ai`, `render`)** | Azure Container Apps **Jobs** (`uaenorth`, event-driven on Azure Storage Queues, `1–2 vCPU / 2–4 GiB`) | **$0** | Zero idle burn; prevents OOM on FFmpeg, Whisper, and Playwright |
| **Database** | Azure DB for PostgreSQL Flexible Server (`indiasouthcentral`, `Burstable B1ms`, 32 GB) | **$0** | PAYG list price ~$12-22/mo; the Azure Students free-offer claim is UNVERIFIED (check Cost analysis for `psql-comixlab-dev`) |
| **Queues** | Azure Storage Queues (`indiasouthcentral`, LRS) | **~$0** | Replaces always-on Temporal containers in Dev |
| **Object Storage** | Cloudflare R2 (`apac`, 10 GB free, $0 egress) | **$0** | Managed via OpenTofu; 24h abort incomplete multipart rule on all 6 buckets |
| **Frontend** | Cloudflare Pages / Workers (Free tier) | **$0** | Hosts Next.js web app |
| **Private Access** | Cloudflare Zero Trust Access (Free up to 50 users) | **$0** | Managed via OpenTofu; gates `app-dev` & `api-dev`; API verifies CF Access JWT |
| **Secrets** | Azure Key Vault (`indiasouthcentral`, Standard, soft-delete + purge protection) | **$0** | Accessed via Managed Identity (no static keys) |
| **OpenTofu State** | Azure Blob Storage (`stcxltfstate`, private, native locking) | **~$0.02** | Covered by $100 student credit |
| **Auth / Email / Obs** | Clerk Free + Resend Free + Sentry Free + Grafana Cloud Free | **$0** | All behind replaceable port interfaces |

**Explicitly Excluded in Dev (Cost Traps):** Azure Load Balancer, Application Gateway, Private Link, NAT Gateway, Azure Cache for Redis, Dedicated Workload Profiles, and always-on Temporal containers.

## 4. Network Privacy ("Not Publicly Accessible")

1. **Workers (`media`, `ai`, `render`):** Zero public ingress; triggered strictly by Azure Storage Queues.
2. **PostgreSQL and Key Vault:** Accessed via Azure Managed Identity and restricted firewall rules; secrets are never committed to Git.
3. **Web and API (`app-dev.comixlab.dpdns.org`, `api-dev.comixlab.dpdns.org`):** Proxied through Cloudflare and gated by **Cloudflare Zero Trust Access** (allowlist restricted to authorized team emails). FastAPI validates the `Cf-Access-Jwt-Assertion` header on every request in `dev`, rejecting any direct bypass attempt.

## 5. Domains and Subdomains

- **Dev:** `app-dev.comixlab.dpdns.org` (Web), `api-dev.comixlab.dpdns.org` (API).
- **Prod (Future, owned domain):** `app.<domain>` and `api.<domain>` (no environment prefix).
- **Contact Email:** `contact@comixlab.dpdns.org` (routed via Cloudflare).

## 6. Storage Buckets (Cloudflare R2)

All object keys are prefixed `<workspace_id>/<project_id>/...` for O(1) prefix deletion and strict tenant isolation. All 6 buckets are provisioned in `apac` with a 24-hour abort incomplete multipart upload lifecycle rule:

- `cxl-source-videos-dev` — Auto-delete after 30 days; abort incomplete multipart uploads after 24 hours.
- `cxl-working-media-dev` — Auto-delete on job completion/failure (7-day safety TTL).
- `cxl-story-documents-dev` — Versioned JSON documents.
- `cxl-panel-assets-dev` — Stylized panel images.
- `cxl-exports-dev` — Rendered PDF, PNG, and ZIP exports.
- `cxl-eval-clips-dev` — Rights-cleared benchmark clips (isolated from user data).

## 7. Infrastructure as Code (`ComixLab/infrastructure`)

- **Tool:** **OpenTofu** (v1.8+) with `azurerm` (`~> 4.x`), `Azure/azapi` (`~> 2.5`), and `cloudflare/cloudflare` (`~> 5.0`) providers.
- **Rules:** Zero manual portal edits; every change goes through a PR with `tofu plan` review; remote state lives in Azure Blob Storage; GitHub Actions authenticates to Azure via OIDC (Federated Credentials) with no long-lived static keys.

```text
infrastructure/
├── bootstrap/                  # One-time remote state storage account setup
├── modules/
│   ├── container_apps_env/     # Log Analytics + azapi WorkloadProfiles Managed Environment
│   ├── container_app_api/
│   ├── container_app_job/
│   ├── postgres/
│   ├── storage_queues/
│   ├── key_vault/
│   ├── cloudflare_r2/          # 6 R2 buckets + lifecycle rules
│   └── cloudflare_access/      # Proxied DNS CNAME + Zero Trust Access apps & policy
└── environments/
    ├── dev/
    └── prod/                   # Empty skeleton until launch gate
```

## 8. Local Development (macOS / Apple Silicon)

- `docker-compose.yml` runs PostgreSQL, Azurite (Azure Queue emulator), MinIO (R2/S3 emulator), API, Web, and Workers locally.
- Local builds use native ARM64 for speed; GitHub Actions builds and pushes `linux/amd64` images to GHCR (`ghcr.io/comixlab/comixlab-api:dev` and `ghcr.io/comixlab/comixlab-worker:dev`, public packages matching the Apache-2.0 repo) for Azure Container Apps.

## 9. Monitoring, Budgets, and Backup

- **Azure Budget Alerts:** Hard alerts (`comixlab-student-guardrail`) at $10, $25, $50, and $75 against the $100 student credit, provisioned at subscription scope outside CI so the GitHub Actions OIDC service principal stays least-privilege scoped to `rg-comixlab-dev`.
- **Backups:** Azure PostgreSQL automated daily backups (7-day retention in dev; 30-day + monthly restore drill in prod). Application-level versioned object keys on `story-documents` and `panel-assets`.
- **Launch Gate (Before Prod):** Paid Azure subscription, paid AI tier, owned domain, legal review, k6 load test, tested disaster recovery, and named on-call owner.
