# Whisper Studio — Multi-Environment Deployment & Hybrid Routing

## GitFlow Promotion Model

```
feature/* ──PR + CI──▶ development ──PR + CI──▶ staging ──PR + CI──▶ main
                            │                      │                   │
                            ▼                      ▼                   ▼
                 dev.vakedit.com/whisper/  staging.vakedit.com/whisper/  vakedit.com/whisper/
                     127.0.0.1:8101/8201       127.0.0.1:8102/8202       127.0.0.1:8103/8203
```

## Hybrid Traffic & Reverse-Proxy Architecture

Whisper Studio runs in isolated Docker Compose stacks on the VPS (`103.158.239.152`) across all three environments (`whisper-dev`, `whisper-staging`, `whisper-prod`):

- **Production (`vakedit.com/whisper/*`)**: Served through **AWS CloudFront** (`vakedit-server-prod`) which proxies `/whisper` and `/whisper/*` over HTTPS to **`https://whisper.vakedit.com`** on the VPS Nginx (`103.158.239.152`, wildcard `*.vakedit.com` TLS cert), forwarding to `127.0.0.1:8103` (UI) and `127.0.0.1:8203` (FastAPI).
- **Staging (`staging.vakedit.com/whisper/*`)**: Served directly by VPS Nginx (`103.158.239.152`) -> `127.0.0.1:8102` / `127.0.0.1:8202` (also reachable via `whisper-staging.vakedit.com`).
- **Development (`dev.vakedit.com/whisper/*`)**: Served directly by VPS Nginx (`103.158.239.152`) -> `127.0.0.1:8101` / `127.0.0.1:8201` (also reachable via `whisper-dev.vakedit.com`).
- **Legacy Redirects**: `https://shashankbisht.com/whisper*`, `/whisper-staging*`, and `/whisper-dev*` issue `301`/`308` redirects to the corresponding `vakedit.com` URLs.

### How `vakedit-server` Connects to Whisper Studio
- **Dev & Staging (VPS Docker)**: `vakedit-dev-server-1` (`8301`) and `vakedit-staging-server-1` (`8302`) call Whisper via `http://host.docker.internal:8201/api/v1` and `http://host.docker.internal:8202/api/v1`.
- **Production (AWS ECS Fargate)**: `vakedit-server-prod` calls `https://vakedit.com/whisper/api/v1` (routed via CloudFront -> `https://whisper.vakedit.com` -> `127.0.0.1:8203`).

## GitHub Branch Protection Rules

Configure under **Settings → Branches → Add branch protection rule**:

### `main` (Production) & `staging` (Pre-Production)
- **Require a pull request before merging**: Enabled (minimum 1 approval for `main`).
- **Dismiss stale pull request approvals when new commits are pushed**: Enabled.
- **Require status checks to pass before merging**: Enabled.
  - Required checks:
    - `Backend Lint, Compile & Pytest`
    - `Frontend Typecheck, Vitest & Build`
    - `Docker Compose Config Validation`
- **Require branches to be up to date before merging**: Enabled.
- **Require conversation resolution before merging**: Enabled.
- **Do not allow bypassing the above settings**: Enabled.
- **Restrict force pushes / deletions**: Enabled.

### `development` (Integration)
- **Require status checks to pass before merging**: Enabled (`Backend Lint, Compile & Pytest`, `Frontend Typecheck, Vitest & Build`, `Docker Compose Config Validation`).
- **Restrict force pushes / deletions**: Enabled.

## GitHub Environments & Secrets

Create three GitHub Environments under **Settings → Environments**:
1. `development`
2. `staging`
3. `production` (recommended: add required reviewers / deployment branch policy `main` only)

Configure Environment/Repository Secrets under **Settings → Secrets and variables → Actions**:
- `SSH_HOST`: `103.158.239.152`
- `SSH_PORT`: `22`
- `SSH_USER`: `shashankbisht`
- `SSH_PRIVATE_KEY`: Contents of `~/.ssh/github_actions_key` on the deployment server (never commit private keys to Git).

## Server-Side Isolation Layout (`~/deployments/whisper-studio/`)

| Branch | Env | Server Path | Compose Project | Frontend Port | API Port | Public URL | Origin Hostname (VPS) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `development` | `dev` | `~/deployments/whisper-studio/dev` | `whisper-dev` | `127.0.0.1:8101` | `127.0.0.1:8201` | `https://dev.vakedit.com/whisper/` | `whisper-dev.vakedit.com` |
| `staging` | `staging` | `~/deployments/whisper-studio/staging` | `whisper-staging` | `127.0.0.1:8102` | `127.0.0.1:8202` | `https://staging.vakedit.com/whisper/` | `whisper-staging.vakedit.com` |
| `main` | `production` | `~/deployments/whisper-studio/prod` | `whisper-prod` | `127.0.0.1:8103` | `127.0.0.1:8203` | `https://vakedit.com/whisper/` | `whisper.vakedit.com` / `whisper-prod.vakedit.com` |
