# Delivery or Die — Oracle Cloud Ubuntu deployment (v1.2)

Your dashboard screenshot shows the reserved hostname is **curmudgeonly-frothier-tami.ngrok-free.dev**, NOT .ngrok-free.app.

## Requirements
- Oracle Ubuntu 22.04 or 24.04 VM with internet access, your SSH private key and public IP.
- Existing Windows DOD_Integration `.env` credentials and local `data/` approval queue.
- Your own ngrok account authtoken. Do not paste credentials into a chat.
- Sufficient VM RAM/storage for Python; optional Ollama is **not** part of this migration.

## 1. Connect from Windows PowerShell

```powershell
ssh -i "C:\path\to\oracle_key.key" ubuntu@YOUR_ORACLE_PUBLIC_IP
```

Default username is `ubuntu` for Oracle Ubuntu images; other images may use a different user.
Keep OCI inbound firewall rules limited to SSH port 22 from your own IP where practical. MCP port 8000 must **not** be open to the internet.

## 2. Transfer the deployment package

On your Windows PC, extract the supplied Oracle deployment ZIP. Transfer the extracted folder:

```powershell
scp -i "C:\path\to\oracle_key.key" -r "C:\path\to\DOD_Oracle_Deployment_v1.2" ubuntu@YOUR_ORACLE_PUBLIC_IP:~/
```

Then stop the **Windows** MCP and bot before copying the database, to prevent concurrent writers and inconsistent SQLite backups. Copy your existing `.env` and entire `data/` directory into the server folder. Example:

```powershell
scp -i "C:\path\to\oracle_key.key" "C:\path\to\DOD_Integration\.env" ubuntu@YOUR_ORACLE_PUBLIC_IP:~/DOD_Oracle_Deployment_v1.2/.env
scp -i "C:\path\to\oracle_key.key" -r "C:\path\to\DOD_Integration\data" ubuntu@YOUR_ORACLE_PUBLIC_IP:~/DOD_Oracle_Deployment_v1.2/
```

Do not overwrite data on a running server and keep a private backup. If source data/ folder doesn't exist yet, the installer creates one.

## 3. Install Python dependencies

SSH into the VM:

```bash
cd ~/DOD_Oracle_Deployment_v1.2
bash linux/INSTALL_ORACLE_UBUNTU.sh
```

## 4. Install ngrok

Use ngrok's Linux installation instructions: https://ngrok.com/download/linux
Then configure your own ngrok authtoken **on the VM**, in a private SSH session:

```bash
ngrok config add-authtoken YOUR_NGROK_AUTHTOKEN
```

Do not include the authtoken in screenshots, logs, or chat. You must stop the Windows ngrok tunnel before starting the VM's tunnel for the same free dev domain.

## 5. Configure `.env`

```bash
cd ~/DOD_Oracle_Deployment_v1.2
nano .env
chmod 600 .env
```

Ensure these values are present (retain your existing Discord, Jira, Confluence and GitHub OAuth secrets):

```env
PUBLIC_BASE_URL=https://curmudgeonly-frothier-tami.ngrok-free.dev
FASTMCP_HTTP_ALLOWED_HOSTS=["curmudgeonly-frothier-tami.ngrok-free.dev"]
MCP_PORT=8000
ENABLE_CHANNEL_HISTORY=true
DISCORD_HISTORY_MODE=all_except
```

IMPORTANT: Existing v1.2 code reads `PUBLIC_BASE_URL` and `MCP_PORT`, and FastMCP reads the optional allowed-host configuration according to version; do not put `/mcp` into `PUBLIC_BASE_URL`. Keep `DISCORD_BLOCKED_CHANNEL_IDS` and `DISCORD_BLOCKED_CATEGORY_IDS` if already set. Confirm `OLLAMA_ENABLED=false` unless an Ollama instance is installed on the Oracle VM.

Make sure the GitHub OAuth application callback is exactly:
`https://curmudgeonly-frothier-tami.ngrok-free.dev/auth/callback`

ChatGPT plugin server URL must be exactly:
`https://curmudgeonly-frothier-tami.ngrok-free.dev/mcp`

## 6. Start as persistent systemd services

```bash
bash linux/INSTALL_SERVICES.sh
sudo systemctl start dod-mcp dod-discord dod-ngrok
sudo systemctl status dod-mcp dod-discord dod-ngrok --no-pager
```

`INSTALL_SERVICES.sh` creates three auto-start services. All services run under the current unprivileged SSH login user. It assumes ngrok CLI has been installed and authenticated for that same login user.

Logs and restart:

```bash
sudo journalctl -u dod-mcp -n 50 --no-pager
sudo journalctl -u dod-discord -n 50 --no-pager
sudo journalctl -u dod-ngrok -n 50 --no-pager
sudo systemctl restart dod-mcp dod-discord dod-ngrok
```

## 7. Verify

```bash
bash linux/CHECK_STATUS.sh
```

The metadata response should show `resource` ending in `/mcp` at the permanent `.dev` URL. Then reconnect the ChatGPT plugin, read project links and read a known Discord channel. Test a proposal using Discord `/approvals` and `/review`; do not approve a real write until the correct queue has migrated.

## Security notes
- Never commit/copy `.env` or SSH/ngrok tokens to a shared repo or public folder.
- No public inbound port 8000 or 4040 is required. Keep SSH port 22 restricted if possible.
- Discord needs Message Content Intent enabled to read message text.
- The server's disk `data/dod.sqlite3` contains existing approvals: preserve it when migrating.
- Keep only **one** running Discord bot and one ngrok tunnel for your domain while moving.
- No Ollama local AI is included; installing it requires separate hardware planning.
- Cloud VMs can be stopped/reclaimed, network or DNS can fail, and free tiers have limits. `systemd` auto-start does not guarantee uninterrupted availability.
