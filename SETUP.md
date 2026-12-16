# Delivery or Die: GitHub Actions -> existing Oracle VM

This addon deploys **alongside** the existing ReleaseOps deployment; it does not modify ReleaseOps' workflow or files. The existing workflow confirmed the SSH host is reached as `ubuntu` using **production environment** secrets.

## Files in this bundle
- `.github/workflows/deploy-dod.yml` — isolated automatic/manual GitHub deployment.
- `dod-integration/` — the existing DOD v1.2 Python app and Oracle Linux systemd installers.

Copy both into the ROOT of your existing GitHub repo. Commit on a branch, review, merge into `main`. Changes under `dod-integration/` then trigger this workflow automatically. The workflow also supports manual **Run workflow**.

## Secrets
Go to GitHub Repo -> Settings -> Environments -> `production` -> Environment secrets.

Reuse the existing secrets, unchanged:
- `DEPLOY_HOST`
- `DEPLOY_SSH_KEY`
- `DEPLOY_KNOWN_HOSTS`

Create two NEW environment secrets:
- `DOD_ENV_FILE`: the **entire contents** of your current Windows `DOD_Integration/.env` file. Paste the whole file using GitHub's secret entry UI. GitHub encrypts it at rest and does not permit rereading its value. Ensure the PUBLIC_BASE_URL and FASTMCP_HTTP_ALLOWED_HOSTS use `curmudgeonly-frothier-tami.ngrok-free.dev`, with no `/mcp` in PUBLIC_BASE_URL. Keep the blocked Discord IDs/categories.
- `DOD_NGROK_AUTHTOKEN`: ngrok account authtoken from your ngrok dashboard. This is different from your domain URL.

**Do not commit `.env`, token files, or SQLite data.** Only trusted repository admins should be able to modify deployment workflow code; protect the `production` environment with required reviewers and `main` branch deployment rules.

## Before switching
1. Confirm the VM is Ubuntu and its SSH user has passwordless `sudo` for service installation, like your existing ReleaseOps deployment. If it doesn't, the workflow will fail safely during setup; it does not remove ReleaseOps.
2. Stop the **Windows** Discord bot and ngrok tunnel before starting the Oracle copy (same bot token and reserved ngrok domain must not run in two places).
3. The script preserves the remote `/home/ubuntu/dod-integration/data` folder. However, it does **not** copy the existing Windows `data/dod.sqlite3` approval queue. If you have pending approvals, back them up and migrate them privately through an authenticated channel *before* activating the Oracle bot; otherwise start a fresh queue only after resolving those pending approvals.
4. Ensure the OAuth callback in your GitHub OAuth App is `https://curmudgeonly-frothier-tami.ngrok-free.dev/auth/callback`, and the ChatGPT MCP app URL is `https://curmudgeonly-frothier-tami.ngrok-free.dev/mcp`.

## First run
GitHub -> Actions -> **Deploy Delivery or Die to Oracle** -> **Run workflow** (branch `main`). The workflow will check SSH, transfer only DOD files to its own directory, provision Python/ngrok if needed, install three `dod-*` systemd units, then verify the OAuth metadata. The workflow may need a few minutes for initial apt/pip installs.

Existing releaseops files and processes are not deliberately changed; any machine-wide package installation, CPU/RAM pressure, or apt lock contention can still affect a shared VM. Check resources before deploying.

## Important warnings
- GitHub environment secrets are accessible to workflow jobs that reference `production`. Protect workflow modifications and the environment approvals.
- The deploy workflow updates the remote DOD `.env` from `DOD_ENV_FILE` on each deployment, keeping timestamped private backups. It preserves `data/`.
- **Do not start the Oracle ngrok service while your Windows ngrok agent is serving the same reserved domain.**
- The scripts use `sudo apt-get` and `sudo systemctl` on the existing VM. They may fail if the current Ubuntu user lacks non-interactive sudo.
- This workflow is untested on your specific Oracle VM; inspect logs and service health before treating it as a production migration.
