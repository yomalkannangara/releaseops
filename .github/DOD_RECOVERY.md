# Recover Oracle production configuration

On December 17, 2026, the GitHub production secret DOD_ENV_FILE was replaced with only the community flag. The [read-only diagnostic](https://github.com/yomalkannangara/releaseops/actions/runs/49989094965) found the core credentials and Discord guards still present in /home/ubuntu/dod-integration/.env. It found six timestamped backups, including .env.backup.20261217054805 with the core credentials and Discord guards present. All three DOD services were active and local port 8000 was listening. The deployment preflight blocks an incomplete GitHub secret before the upload step.

## Restore the GitHub secret after review and approval

The recovery workflow runs manually on main as the repository owner. It copies the selected snapshot over pinned SSH directly into the encryption process. The only uploaded file is ciphertext with one-day retention. The snapshot carries all existing settings verbatim, including protected IDs, reviewer settings and database path. The incomplete GitHub secret supplies no values to recovery. This procedure changes only the GitHub secret and needs no production restart.

1. Merge the reviewed recovery PR after the owner approves it. Its changes are confined to GitHub workflows, scripts and this runbook, outside the DOD automatic deployment path filter.
2. From the repository root on the owner’s Windows machine, with the updated main checked out, authenticated gh available, and no PowerShell transcript running, prepare a user-private key location. The commands below use PowerShell. The only key supplied to GitHub is the public key.

```powershell
python -m pip install cryptography==51.0.1
$dodRecoveryDir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ('Temp\dod-recovery-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dodRecoveryDir | Out-Null
$dodPrivateKey = Join-Path $dodRecoveryDir 'recipient.key'
$dodPublicKey = python .github/scripts/dod_env_recovery.py generate-key --private-key $dodPrivateKey
gh workflow run recover-dod-env.yml --repo yomalkannangara/releaseops --ref main -f snapshot=current -f "recipient_public_key=$dodPublicKey"
```

3. Open **Actions → Export encrypted DOD environment recovery (manual)**. Confirm the run succeeded and copy its numeric run ID. Use the current VM snapshot when it validates. If it becomes unusable, run a new read-only diagnostic and use the timestamp of a verified backup that also contains the protected IDs and approval settings. Generate a fresh one-time key pair for a retry. The recovery workflow rejects a core-only backup that lacks these settings.
4. Replace the placeholder below with this run’s numeric ID. The restore command decrypts in memory and gives the full snapshot to the authenticated GitHub CLI over standard input. Wait for it to report that the secret was updated.

```powershell
$dodRecoveryRun = '<numeric run ID>'
$dodGhPath = (Get-Command gh -CommandType Application | Select-Object -First 1).Source
gh run download $dodRecoveryRun --repo yomalkannangara/releaseops --name "dod-env-recovery-$dodRecoveryRun" --dir $dodRecoveryDir
$dodArtifact = Join-Path $dodRecoveryDir 'dod-env-recovery.bin'
python .github/scripts/dod_env_recovery.py restore-secret --private-key $dodPrivateKey --artifact $dodArtifact --gh $dodGhPath
gh workflow run diagnose-dod.yml --repo yomalkannangara/releaseops --ref main -f verify_integrations=true
```

5. Check the diagnostic for required secret keys, active DOD services, Discord approval commands present, and Jira and Confluence read access. The optional integration check reads registered Discord commands and existing resources with GET requests. It creates no proposals and performs no Jira/Confluence writes. A reviewer can also run /approvals and inspect an existing proposal with /review. Actual approval execution should use a deliberately approved test proposal in staging.
6. After successful verification, delete the exact key and encrypted artifact files from the local private directory. Avoid pasting any configuration into GitHub, terminal output or chat. The owner can perform the whole recovery without SSH access.

## Enable or disable community mode separately

This procedure supersedes adding the flag to the secret when using the community v2.0 guide.

After separate approval for a Discord restart, verify the Discord application’s Server Members Intent and least-privilege permissions. Add or update DOD_COMMUNITY_ENABLED under **Settings → Environments → production → Environment variables**. Use true to enable or false to disable. Keep the restored DOD_ENV_FILE intact. Setting the variable alone triggers no service changes.

Run **Actions → Apply Oracle community flag (Discord restart) → Run workflow**, select main, and check the restart confirmation box. The equivalent GitHub CLI commands are:

```powershell
gh variable set DOD_COMMUNITY_ENABLED --env production --repo yomalkannangara/releaseops --body true
gh workflow run configure-dod-community.yml --repo yomalkannangara/releaseops --ref main -f confirm_discord_restart=true
```

The workflow verifies the VM configuration first and writes one systemd drop-in for dod-discord. The app reads this process variable ahead of the entry in .env. It restarts just Discord, waits for a fresh Gateway command sync, and tries to restore and restart with the prior override if the new invocation does not sync. Future ordinary deployments retain the override. To disable, set the variable to false and run the same manual workflow. Creating Management channels still requires the separate Discord administrator setup command and authorization to change server permissions.
