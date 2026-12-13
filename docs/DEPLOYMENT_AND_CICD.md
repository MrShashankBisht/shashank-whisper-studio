# Whisper Studio — Multi-Environment Deployment & GitFlow CI/CD

## GitFlow Promotion Model

```
feature/* ──PR + CI──▶ development ──PR + CI──▶ staging ──PR + CI──▶ main
                            │                      │                   │
                            ▼                      ▼                   ▼
                     /whisper-dev/         /whisper-staging/       /whisper/
                     127.0.0.1:8101/8201   127.0.0.1:8102/8202   127.0.0.1:8103/8203
```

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

Configure Repository Secrets (or Environment Secrets) under **Settings → Secrets and variables → Actions**:
- `SSH_HOST`: Server IP or hostname (`103.158.239.152` or `shashankbisht.com`)
- `SSH_PORT`: `22`
- `SSH_USER`: `shashankbisht`
- `SSH_PRIVATE_KEY`: Contents of `~/.ssh/github_actions_key` on the deployment server (never commit private keys to Git).

## Server-Side Isolation Layout (`~/deployments/whisper-studio/`)

| Branch | Env | Server Path | Compose Project | Frontend Port | API Port | Public URL |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `development` | `dev` | `~/deployments/whisper-studio/dev` | `whisper-dev` | `127.0.0.1:8101` | `127.0.0.1:8201` | `https://www.shashankbisht.com/whisper-dev/` |
| `staging` | `staging` | `~/deployments/whisper-studio/staging` | `whisper-staging` | `127.0.0.1:8102` | `127.0.0.1:8202` | `https://www.shashankbisht.com/whisper-staging/` |
| `main` | `production` | `~/deployments/whisper-studio/prod` | `whisper-prod` | `127.0.0.1:8103` | `127.0.0.1:8203` | `https://www.shashankbisht.com/whisper/` |
