# Discord UI v2 review guide

This branch upgrades the existing DOD bot and MCP server. It does not change the ReleaseOps application, Docker Compose, Caddy, Jira or Confluence content. The MCP server still binds to `127.0.0.1:8000` and retains GitHub OAuth allowlisting. No deployment or live posting is part of this PR.

## Configuration for a later approved deployment

Append this exact line to the **existing, complete** GitHub production `DOD_ENV_FILE` secret:

```dotenv
DISCORD_APPROVER_ROLE_IDS=1582651180969107466
```

This is the Developer role ID supplied by the server owner. Do not replace `DOD_ENV_FILE` with `.env.example`; preserve all current credentials, blocked IDs, OAuth settings and `DATABASE_PATH`. The bot checks the configured DOD guild and fetches the member's current role IDs from Discord for **each** review, acknowledgement, approval, rejection and UI button interaction. Owner and `APPROVER_USER_IDS` access remain. The role grants approval commands only, not server management.

The role ID has been configured in the parser and example file; production role membership and the ID's correspondence to the live Developer role still need verification at deployment time. The feature fails closed if the member lookup fails.

## Approval flow

1. A proposal is staged in the existing SQLite queue. The public `#jira-approvals` notification contains only its ID and action.
2. A reviewer runs `/review id:<ID>`. The response is ephemeral, with a summary embed and an attached `proposal-<ID>-exact.json` containing the **complete stored payload bytes**. Long descriptions are in that file; card summaries explicitly point to it.
3. After inspection, the reviewer selects **I inspected the exact payload** or runs `/acknowledge id:<ID>` (also works after a bot restart). The database stores the reviewer, the current payload SHA-256 and an audit event.
4. `/approve` or the Approve button checks current guild membership and atomically claims only a pending proposal acknowledged by that same reviewer for the current payload hash. A second click, another reviewer, a changed payload, or a concurrent claim cannot execute it again. `/reject` remains available to authorized reviewers without acknowledgement.

Approval/rejection cards show reviewer, status and result. The durable audit table records delivery, acknowledgement, claim and outcome. The original `pending` table and approval database are migrated in place with additive tables only.

## Rich Discord cards

`discord_card_template` returns the suggested section outline and style for an authorized channel. The outlines distinguish project overview, links, roadmap, announcements, meetings, gameplay, deliveries/progression, combat, world/lore, technical and team updates. `preview_discord_card` is a dry run: it resolves and authorizes a channel but sends nothing. `publish_discord_card` publishes or updates a card series, keyed by a lowercase `post_key` within a stable channel ID. All three tools require the existing GitHub OAuth allowlist. `publish_discord_card` is a Discord-only action and cannot execute Jira/Confluence writes.

| Parameter | Meaning |
| --- | --- |
| `channel` | Numeric channel ID preferred; names reject ambiguity. |
| `post_key` | Stable 1–80 character key for idempotent updates. |
| `title`, `description` | Required card text; long descriptions split without loss. |
| `sections` | Optional `[{"title":"...","text":"..."}]` fields. |
| `links` | Optional `[{"label":"...","url":"https://..."}]` links. |
| `thumbnail_url` | Optional HTTPS thumbnail. |
| `image_url`, `image_description` | Optional HTTPS image and required readable description. |
| `image_base64`, `image_filename`, `image_description` | Optional PNG/JPEG/WebP/GIF attachment on publish; max 8 MB. Use instead of `image_url`. |
| `revision` | Optional revision text in the card footer. |

The renderer enforces Discord embed size/count limits and uses one embed per message. The API calls set `allowed_mentions` to an empty parse list. The publisher rechecks the configured guild's channel, category ID, blocked child IDs, private/staff names and ordinary team role visibility just before each write. It cannot edit another author's message. Message IDs, revision, content hash and state are stored in SQLite. Discord's `enforce_nonce` and a fail-closed uncertain state protect against duplicate sends after an interrupted request. An uncertain state requires operator reconciliation; the tool will not post again automatically. If an update changes the number of messages or replaces an attached image, use a new post key after review, because this integration has no delete operation.

The new MCP schemas require a ChatGPT plugin refresh/reconnect after a later approved deployment. Existing read, channel creation, message send/edit, rename and proposal tools remain.

## Offline previews and visual examples

`examples/all_permitted_channel_previews.json` contains **25** offline card previews generated from the public channel IDs returned by `list_discord_channels` on 2026-12-17. The snapshot includes duplicate `#general` names with distinct IDs and omits protected/private channels. The generator uses sample wording, not project claims. Re-run `examples/generate_previews.py` with a fresh permitted-channel snapshot when channel structure changes. It does not connect to Discord or post anything.

### Reviewer card example

> 🟠 **Proposal #42 · Jira Update**<br>
> **Status** Pending · **Target** [KAN-7](https://yomalkannangara.atlassian.net/browse/KAN-7)<br>
> **Submitted by** mcp:github:example · **Reviewer** @Developer<br>
> **Summary** Update the delivery brief… (see exact payload attachment)<br>
> **Working decisions** See exact payload attachment<br>
> **Open questions** See exact payload attachment<br>
> **Affected fields** description, issue_key<br>
> 📎 `proposal-42-exact.json` · complete stored payload<br>
> **I inspected the exact payload** · **Approve** · **Reject**

### Public project announcement example

> 🔵 **Delivery or Die · Project Briefing**<br>
> A concise project introduction with verified copy.<br>
> **Where to start** Read the [DOD Confluence space](https://yomalkannangara.atlassian.net/wiki/spaces/DOD).<br>
> **Next steps** Follow the roadmap and channel updates.<br>
> 🖼️ Optional image with a description for accessibility<br>
> Delivery or Die · Project overview · rev preview-v2

These are layout examples only. No proposal or project announcement was sent to Discord during PR preparation.

## Later canary checklist

After separate merge/deployment approval, use the user-selected public `#programming` channel ID `1582654010832330852`: preview the final verified copy, post **one** card to that channel, confirm desktop/mobile readability, open links, load the image, retry the same `post_key` and verify `unchanged`, then update that same bot-authored post and confirm the stored message ID is reused. Check the OAuth metadata endpoint and that Administrations/private IDs still reject. Do not bulk-post.
