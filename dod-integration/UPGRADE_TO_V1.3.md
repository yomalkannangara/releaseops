# Delivery or Die Discord management v1.3

The MCP server adds list, create, send, bot message edit, and rename tools for ordinary, publicly visible text channels in any category of the configured DOD guild, including categories added later. The existing history tool and Jira/Confluence proposal approval path remain in place. There are no delete, role, permission, webhook, invite, or administrator tools.

## Production configuration

Before merging the PR, edit the **existing** GitHub `production` environment secret `DOD_ENV_FILE`. Preserve every existing line, credential, and blocked ID. Add or update these exact keys:

```env
ENABLE_CHANNEL_HISTORY=true
DISCORD_HISTORY_MODE=all_except
DISCORD_ACTIONS_ENABLED=true
DISCORD_BLOCKED_CATEGORY_IDS=ACTUAL_ADMINISTRATIONS_CATEGORY_ID
DISCORD_BLOCKED_CHANNEL_IDS=EXISTING_IDS_AND_ALL_ADMINISTRATIONS_CHILD_IDS
DISCORD_APPROVAL_CHANNEL_ID=
```

`DISCORD_BLOCKED_CATEGORY_IDS` must contain the real numeric ID of **Administrations** even if the category is renamed. Append it to any existing comma separated IDs. Add the numeric ID of **every current and known former child channel under Administrations**, including non-text channels, to `DISCORD_BLOCKED_CHANNEL_IDS`, preserving its existing values. Those IDs remain denied after a move or rename. The service refuses channel operations if it sees a protected child absent from that list. Former child IDs cannot be inferred from Discord's current channel list, so retain them in the secret permanently. If a category that should be protected has another ID, add it too. The service rejects history and actions if the blocked category ID list is empty. Category and channel names, private overwrites, and ordinary team role visibility are checked in every category, including future ones.

Create `jira-approvals` with `create_discord_channel(name="jira-approvals", category="Team HQ")` after deployment, or create it manually inside a safe, publicly visible team category. Check that it is visible to ordinary team roles and that the bot has View Channel, Send Messages, and Read Message History. Copy the returned channel ID into `DISCORD_APPROVAL_CHANNEL_ID` in the **existing** `DOD_ENV_FILE` secret, preserving all other lines. Redeploy using the existing workflow only after approval for that production change. Notifications require this stable ID; a missing ID leaves proposals pending and returns `not_posted: approval_channel_id_not_configured`. Duplicate channel names are rejected as ambiguous, so the notification never chooses one by name.

The bot needs only View Channel, Read Message History, Send Messages, and Manage Channels in intended public team categories. Do not grant Administrator, Manage Roles, Manage Webhooks, Manage Guild, or Manage Messages. Deny the bot role View Channel on Administrations and sync its child permissions as a second layer. Message Content Intent is needed for history text.

## Deployment and verification

The existing `deploy-dod.yml` runs on main changes under `dod-integration/**`. It deploys the DOD services independently of ReleaseOps, keeps MCP bound to `127.0.0.1:8000`, and excludes `data` and `.env` from its release archive. Its production secret replaces the runtime `.env` and backs up the prior copy. The approval SQLite database in `data` is preserved. Do not upload the example environment file or a local database.

After approval and merge, verify the deployment workflow is green. Check `https://curmudgeonly-frothier-tami.ngrok-free.dev/.well-known/oauth-protected-resource/mcp` has resource `https://curmudgeonly-frothier-tami.ngrok-free.dev/mcp`. Refresh the ChatGPT plugin and confirm `list_discord_channels`, `create_discord_channel`, `send_discord_message`, `edit_discord_message`, and `rename_discord_channel` appear. Make a test Jira proposal and confirm it remains pending until an authorized reviewer explicitly uses `/approve` in Discord; the notification itself is never an approval.

Run tests with `python -m unittest discover -s tests -v` from `dod-integration`.
