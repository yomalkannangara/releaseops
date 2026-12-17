# Delivery or Die — Discord bot + ChatGPT MCP integration

For reviewer cards, Developer-role approval access, safe rich Discord embeds and the later canary procedure, see [Discord UI v2 review guide](UPGRADE_TO_V2.md).

For illustrated announcements, private Management logs, moderation commands and staged deployment, see [Oracle community v2.0](COMMUNITY_V2.md).

**Free-first · Windows · Python 3.11+ · Uses the existing DOD Setup Helper bot**

This is a self-hosted **two-part** integration; installing it does **not** automatically connect a custom app to your ChatGPT account. It does not create a new Discord server or channels. It also does not repair previous Discord permissions: the bot has to be able to see and respond in at least one channel.

## What works

- **Discord bot:** `/task`, `/edit_task`, `/change_status`, `/comment`, `/meeting` (modal), `/decision`, `/append`, `/jira`, `/progress`, `/docs`, `/summarize`, `/approvals`, `/review`, `/approve`, `/reject`, `/dod_help`.
- **Remote MCP for ChatGPT:** read DOD Confluence classic pages, read Jira KAN issues, optionally read allowlisted Discord channel history; propose Jira tasks, comments, description replacements, status changes, Confluence meeting notes, decision pages and page append operations.
- **All writes are staged** in an SQLite approval queue. Nothing changes in Jira or Confluence until the Discord owner/authorized reviewer explicitly runs `/approve id:<number>`; `/review id:<number>` displays the exact proposed write.
- **Local AI optional:** [Ollama](https://ollama.com) summarizes Sinhala, English or Singlish meeting notes (quality varies); no paid AI API. The script never transcribes or records meetings.
- **Security:** secrets live only in `.env`, GitHub OAuth authenticates remote MCP clients, a GitHub username allowlist further restricts access, Discord owner or explicit ID allowlists control commands and approvals, operations are restricted to Jira `KAN` and Confluence DOD space `65797`.

**Limitations:** Confluence decision entries are created as *child pages under the Decision Register section*, not as rows in the pre-existing Confluence Decision Register database. The bot can append to classic DOD pages but does not safely rewrite complex rich-content live docs. The approved GCD page 229540 is deliberately protected. The bot's `/progress` lists recent issues, not a computed burndown. A ChatGPT custom MCP connection is only available to accounts/workspaces where the product allows it.

## Step 1 — Install Python and unpack

1. Install **Python 3.11 or 3.12** from https://www.python.org/downloads/; check **Add Python to PATH**. Python 3.13 may work but isn't the target.
2. Extract the ZIP to a writable folder, for example `C:\DOD-Integration` (not inside protected `Program Files`).
3. Double-click **`windows\INSTALL_WINDOWS.bat`**. It creates `.venv`, downloads Python packages and copies `.env.example` to `.env` when absent. Internet is needed for the first install.
4. Open `.env` with Notepad. Never paste the `.env` contents or bot/Atlassian/GitHub tokens into Discord or ChatGPT.

## Step 2 — Reuse the DOD Setup Helper Discord bot

1. Go to https://discord.com/developers/applications and select **the existing DOD Setup Helper application**. Do **not** create another application.
2. On **General Information** copy the Application ID into `DISCORD_APPLICATION_ID`.
3. Under **Bot**, obtain the bot's token; put it in `DISCORD_BOT_TOKEN` in `.env`. If you reset this token, the old setup script's token stops working. Never share it.
4. Confirm `DISCORD_GUILD_ID=1582649271696629803` matches your current Delivery or Die | Studio server. Set `TEAM_USER_IDS` to comma-separated developer user IDs; leave `APPROVER_USER_IDS` empty if only the server owner should approve. User IDs come from Discord **User Settings → Advanced → Developer Mode**, then right-click user → Copy User ID. The server owner can use every command without being listed.
5. On Discord's **OAuth2/Installation** settings, enable **Guild Install** for scopes `bot` and `applications.commands`. For bot permissions choose **View Channels**, **Send Messages** and **Read Message History**. No Administrator or Manage Roles/Channels permissions are needed for this integration.
6. If you need to reinstall/update the existing bot, run `windows\OPEN_INVITE_LINK.bat` and authorize it for this server. Do not attempt to fix the old server setup permissions with this integration; those are separate.
7. Run `windows\START_DISCORD_BOT.bat`; the bot logs in and syncs its slash commands to *this* guild. It must remain running to respond to commands. Type `/dod_help` in a channel visible to the bot.

**Bot can't send messages?** Check it has View Channel, Send Messages, and permission to use application commands in that channel. `/approve` does not need Manage Channels or Manage Roles. The prior Discord server category-creation error has no impact on this command bot if it can see the channel.

## Step 3 — Set Atlassian credentials

1. Sign into **the same Atlassian site**: https://yomalkannangara.atlassian.net
2. Create an **Atlassian API token** at https://id.atlassian.com/manage-profile/security/api-tokens . Use only an Atlassian account authorized to modify this Jira project and Confluence space. Paste its email and token into `ATLASSIAN_EMAIL` and `ATLASSIAN_API_TOKEN` in `.env`. Check current Atlassian API-token policy and permission restrictions before use.
3. The kit is preconfigured for Jira **KAN**, Confluence **DOD** (space ID **65797**), Meetings parent **98355**, Decision Register parent **262344**, approved GCD **229540** and working GDD **262430**.
4. Test safely in Discord: `/jira issue:KAN-30`, then `/task title:Test task details:Trial request parent:KAN-2`. Check `/approvals` and `/review id:<number>` before approving. Creating the test ticket is optional; a staged request alone makes **no API write**.

## Step 4 — Set up ChatGPT's custom MCP plugin (OPTIONAL)

The Discord bot works without this step. ChatGPT cloud services **cannot access `localhost` on your Windows PC**. You must host the MCP server behind a publicly reachable **HTTPS** endpoint, protect it with OAuth, and leave the PC/server running.

**4A — Free HTTPS tunnel (for development)**

1. Download [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/). For a local test, run in a separate terminal: `cloudflared tunnel --url http://localhost:8000`.
2. Cloudflared prints a randomized `https://...trycloudflare.com` address. Put the URL **without `/mcp`** in `PUBLIC_BASE_URL`. These temporary URLs may change when restarted; when changed, redo the OAuth callback and custom MCP connection. A stable named tunnel/domain is more appropriate for ongoing use and may introduce hosting/domain costs.
3. For a long-lived deployment, prefer a stable HTTPS hostname, persistent OAuth token/client storage, OS account isolation, monitoring and regular backups. The sample OAuth provider may require a new login after restart.

**4B — GitHub OAuth (free)**

1. Visit https://github.com/settings/developers → **OAuth Apps → New OAuth App**. This is **not** another Discord application.
2. Application name: `DOD ChatGPT MCP`.
3. Homepage URL: your `PUBLIC_BASE_URL`, e.g. `https://your-subdomain.trycloudflare.com`.
4. Authorization callback URL: `https://your-subdomain.trycloudflare.com/auth/callback`.
5. Copy the OAuth **Client ID** and generated **Client Secret** into `GITHUB_OAUTH_CLIENT_ID` and `GITHUB_OAUTH_CLIENT_SECRET`. Put **only the exact GitHub usernames you trust** in `MCP_ALLOWED_GITHUB_USERS`, for example `mygithubname`. The integration intentionally refuses to start if this allowlist or OAuth credentials are blank.
6. Start `windows\START_MCP_SERVER.bat`; this binds only to `127.0.0.1:8000`. Start the Cloudflare HTTPS tunnel as above. The HTTPS endpoint is `PUBLIC_BASE_URL + /mcp`.
7. In ChatGPT, where custom MCP apps are supported, find **Plugins / Apps → Add custom MCP server**; paste `https://your-public-hostname/mcp` and complete the GitHub OAuth authorization. Exact menu text and availability may vary by account and workspace. If the connection test reports a callback error, check the HTTPS base URL and GitHub callback exactly match.
8. Test from ChatGPT: **"Use the DOD integration's project_links tool"**; then **"Read Jira KAN-30"**. To stage a write: **"Propose a Jira task (do not execute it)"**. Approve separately in Discord using `/review id:<id>` and `/approve id:<id>`.

The OAuth security boundary is **GitHub login + explicit allowlist**. Never deploy an unauthenticated tunnel. Do not rely on hiding the MCP URL as authentication.

**Discord history access (updated in v1.1):** The default remains `allowlist`; turn on `ENABLE_CHANNEL_HISTORY=true` plus `DISCORD_ALLOWED_CHANNEL_IDS=123456789,...` to permit selected channels. For automatic team-channel access, instead use:

```env
ENABLE_CHANNEL_HISTORY=true
DISCORD_HISTORY_MODE=all_except
DISCORD_BLOCKED_CHANNEL_IDS=
DISCORD_BLOCKED_CATEGORY_IDS=
```

In `all_except` mode, new **ordinary text channels** are automatically readable only when located under these original DOD categories: **00・WELCOME, 01・INFORMATION, 02・TEAM HQ, 03・GAME DESIGN, 04・DEVELOPMENT, 05・TESTING**. Management, uncategorized channels, unknown/new categories, private-named channels, and role-restricted subchannels not readable by an ordinary Developer/Game Designer/Artist/Playtester role are denied. This prevents newly created Management channels from becoming readable unexpectedly. You may optionally add explicit blocked channel/category IDs. Explicit blocklists take priority in *both* modes. A category renamed to an unrecognized name is blocked until you review the source and policy. This privacy-first model intentionally does **not** expose absolutely every future server category: new categories require an explicit code review to become eligible.

**Security notes:** A bot being able to see private channels does *not* mean ChatGPT may read them. The MCP validates the channel's guild, category and role overwrites before requesting any messages. The Discord server also requires its own **View Channel** and **Read Message History** permissions for the bot; enable **Message Content Intent** in Discord Developer Portal → Bot and restart the bot/MCP. Have teammates agree that approved team channels may be summarized by ChatGPT. Never include passwords, tokens or personal information in channels authorized for history. Requests for threads/voice channels are rejected.

**Upgrade from v1.0:** Replace the `src/dod` source folder, the `.env.example` template, and `README.md` with the v1.1 kit (or extract the entire kit into a new folder). **Keep the existing `.env`, local `data/` folder and SQLite database**; never overwrite these, or you may lose credentials and pending proposals. Add the four history-related settings above to your existing `.env`. Restart `START_MCP_SERVER.bat` and optionally the Discord bot. The GitHub OAuth app and ngrok address do not need changing for this feature. Back up the original folder before replacing code.

## Step 5 — Free local meeting summarization (OPTIONAL)

1. Install https://ollama.com and then run `ollama pull qwen2.5:7b` (requires several GB of disk/RAM; smaller supported models may fit weaker hardware).
2. Ensure `ollama serve` is running, or start the Ollama app.
3. Set `OLLAMA_ENABLED=true` and optionally adjust `OLLAMA_MODEL` in `.env`.
4. Use `/summarize notes:<mixed Sinhala and English notes>` or ChatGPT MCP `local_meeting_summary`. AI summaries are **drafts**; verify every decision and owner before submitting a proposal. Original Sinhala and mixed-language text can be stored directly in the meeting modal without AI.

## Example workflow

- In Discord `/meeting` → type meeting title and your written notes. The bot queues a Confluence meeting page and returns `Proposal #N`.
- Authorized owner checks `/review id:N` and then `/approve id:N`; the bot creates that page under **08 — Meetings & Discussions**.
- `/task` or MCP `propose_jira_task` creates a separate pending Jira request; reviewer approves it.
- `/decision` or MCP `propose_decision_page` creates a decision **page** under **06 — Decision Register**. **It does not update the Confluence Database rows**. You can copy approved records into that database later.
- `/append` or MCP `propose_confluence_append` proposes adding paragraphs to a DOD page (does not replace content).

## Security and operational notes

- **Least privilege:** The Discord bot needs no channel/role management privileges; the Atlassian account must not have site-admin privileges solely for the bot. GitHub OAuth gates MCP and the GitHub allowlist gates every MCP tool.
- **Explicit human review:** No tool can make an Atlassian change without a separate Discord `/approve` by the server owner or user listed under `APPROVER_USER_IDS`. The MCP service has no approve/execute tool. Only allow people you trust onto the approval list.
- **Private project data:** Discord messages and meeting notes may be visible to users with the corresponding channel and app permissions, and to connected AI services when you request summaries. Get team agreement before sharing private messages to any external service.
- **Local DB:** `data/dod.sqlite3` contains pending content. Restrict filesystem access; back it up. The GitHub OAuth provider may retain tokens in its own storage; inspect its deployment requirements before a permanent public deployment.
- **Replay avoidance:** Pending approvals are atomically claimed once; failures are marked `failed`, not automatically retried. If Atlassian times out after writing, manually check the actual result before submitting a replacement.
- **Jira edits:** `/edit_task` *replaces* a Jira issue description (not an append); review carefully. `/change_status` only works if Jira exposes the requested transition in the issue's current workflow.
- **Avoid prompt injection:** Messages from users, Discord history and issue descriptions are untrusted source material. The bot never executes instructions read in these documents. The optional AI summary should be checked manually.
- **Not instant cloud automation:** The bot and MCP server work only while your PC/server is on and connected. A temporary HTTPS tunnel is for testing, not a reliable 24/7 production host.
- **Usage costs:** Libraries, Discord bot APIs, GitHub OAuth and local Ollama can be used without subscription fees, subject to service terms and any API quotas. Hosted compute, domains and cloud-model usage may cost extra.

## Test and troubleshoot

- `windows\CHECK_CONFIG.bat` prints missing configuration (never prints secrets).
- `windows\TEST_LOCAL.bat` runs offline tests.
- `.env` must not be sent to anyone. If a token leaks, revoke and replace it immediately.
- If Discord commands don't appear: run `/dod_help`, inspect the bot terminal for sync errors, reauthorize `applications.commands` scope, and ensure you are looking in the configured guild.
- If Atlassian returns HTTP 401: verify email and API token. 403: verify account permissions. 404: verify page or issue ID, accessible site, and API route.
- If MCP doesn't connect: check HTTPS tunnel, GitHub callback URL, OAuth allowed user, FastMCP version, and custom plugin eligibility. The native Atlassian ChatGPT integration may still work separately.

## Official implementation references

- Discord: https://discord.com/developers/docs/interactions/application-commands
- Discord OAuth: https://discord.com/developers/docs/topics/oauth2
- Jira REST v3: https://developer.atlassian.com/cloud/jira/platform/rest/v3/
- Confluence REST v2: https://developer.atlassian.com/cloud/confluence/rest/v2/
- FastMCP GitHub OAuth: https://gofastmcp.com/integrations/github
- FastMCP HTTP: https://gofastmcp.com/deployment/http
- OpenAI custom MCP: https://developers.openai.com/plugins/build/app-quickstart
