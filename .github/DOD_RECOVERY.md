# DOD recovery after the partial environment secret

The read-only diagnostic run [49879385780](https://github.com/yomalkannangara/releaseops/actions/runs/49879385780) found that both the GitHub production `DOD_ENV_FILE` secret and the VM's current `.env` contain the new Discord guard settings but lack the original Discord, Atlassian, and GitHub OAuth configuration. The failed deployment copied that partial secret over `.env`. The VM has a complete core-credential backup named `.env.backup.20261216185250`. No secret values were logged or copied by the diagnostic.

The MCP service exits because its OAuth configuration is missing. The Discord bot exits because `DISCORD_BOT_TOKEN` and `DISCORD_GUILD_ID` are missing. ngrok is running, but the MCP service does not listen on port 8000, so the public tunnel returns 502.

## Review and recovery sequence

1. Review the read-only diagnostic and encrypted recovery workflows. They run only on `main` when dispatched by the repository owner, and do not change VM files or restart services. Merging only these workflows and scripts does not match the DOD deployment workflow's push path filter.
2. After approval, generate a one-time X25519 key pair outside the repository with `python .github/scripts/dod_env_recovery.py generate-key --private-key <private-key-path>`. Keep the private key local; the printed public key can be passed to GitHub Actions.
3. Manually run `recover-dod-env.yml` with backup timestamp `20261216185250` and that public key. It reads the named VM backup over the existing pinned SSH connection, overlays only the six new Discord guard keys from the current production secret, encrypts the complete result on the runner, and uploads ciphertext only with one-day retention. It does not alter the VM or the GitHub secret.
4. Download the encrypted artifact through authenticated GitHub CLI. Run `python .github/scripts/dod_env_recovery.py restore-secret --private-key <private-key-path> --artifact <artifact-path> --gh <gh-executable>`. This decrypts in memory and sends the complete `.env` directly to `gh secret set DOD_ENV_FILE --env production` on standard input. It writes no plaintext artifact or log. Delete the ciphertext and one-time private key after verifying the secret update.
5. Run `diagnose-dod.yml` again and confirm all core key statuses are `set`. After separate approval for a production restart, manually run the existing `deploy-dod.yml` on `main`, then verify both DOD services, local port 8000, and the public OAuth metadata endpoint. Check that the Jira/Confluence approval path still stages proposals until a Discord `/approve`.

Do not replace `DOD_ENV_FILE` with `.env.example` or a file containing only the new settings. Keep all existing credentials and blocked IDs. The preflight change in the separate deployment PR prevents an incomplete `DOD_ENV_FILE` from reaching the upload step on future deployments.
