# Delivery or Die Oracle community v2.0

Oracle uses the existing `dod-discord` Gateway service and Discord application. The community Cog loads before the existing guild command sync. The Jira and Confluence approval flow still requires the existing exact payload review, acknowledgement and explicit `/approve`. Its private audit feed observes recorded events and includes only proposal ID, action, actor, event and time.

## Announcement previews

**Welcome in gold** · **Welcome aboard, Courier!**

Member mention and avatar, current server member count, and link buttons for Rules, Project Overview, Roadmap and Gameplay Design. Discord renders the artwork as the embed image.

![Illustrated couriers at the Greenfield Town delivery depot](src/dod/assets/welcome_banner.png)

**Server boost in neon purple** · **Server boost received!**

Member mention and avatar, Discord’s server boost count, and the member’s boost start date when available.

![Purple server boost banner with a courier overlooking the valley](src/dod/assets/boost_banner.png)

The artwork files are the originals from the supplied handoff. Discord controls the card layout and button appearance. Both preview commands respond ephemerally to an administrator in an ordinary team channel. Automatic notices suppress mention notifications.

### Preview response verification

The preview commands acknowledge the interaction immediately, then edit the original private response with the embed and attached artwork. Missing boost counts and boost dates are omitted so the banner can still render. A missing image or failed upload produces a private error instead of leaving Discord's thinking indicator active. If Discord refuses the original edit, Oracle tries a private follow-up. Its journal records only the preview kind, failure stage, exception class and interaction ID; it does not record the image, member details or Discord's exception text.

After the fix is reviewed and deployed, run `/dod-preview-welcome` and `/dod-preview-boost` as a server administrator in an ordinary team channel. Each should show its original banner and clear Discord's thinking indicator. Check the artwork on desktop and mobile. The previews post nothing publicly and create no Management channels. The DOD deployment preflight requires both banner files before the release archive is built. Run **Diagnose Delivery or Die on Oracle (read only)** with integration reads disabled if either preview fails; its safe summary shows deployed artwork status and the latest `kind`, `stage` and `error` from preview failures. An HTTP error from Discord or a missing server file will now appear as a private error to the reviewer.

## Private Management routes

Run `/dod-setup-logs` as a guild administrator from an ordinary team text channel after approving the deployment and setup. The command reports the 12 verified channel IDs privately, reuses existing private channels, and stops on public, ambiguous, moved or protected channels. It never repairs permissions on an existing channel. The category and each log channel must deny `@everyone` view access. The bot validates the destination and its category again before each send, including role and member overwrites. Discord users with Administrator retain Discord’s access to private channels.

| Channel | Events |
| --- | --- |
| `message-delete-logs` | Individual deletions and bulk deletion summaries with up to 10 cached details |
| `message-edit-logs` | Message edits with before/after content when available and a jump link |
| `voice-join-leave-logs` | Voice connection and departure |
| `voice-move-logs` | Movement between ordinary team voice channels |
| `admin-voice-logs` | Oracle moderator moves/disconnects, confirmed native moves/disconnects and server mute/deafen changes |
| `moderation-logs` | Oracle moderation commands and Discord audit entries for bans, kicks, unbans, pruning and timeouts |
| `member-logs` | Joins, departures, nickname and role assignments |
| `role-logs` | Role creation, deletion and updates |
| `channel-logs` | Creation, deletion and changes within ordinary team scope |
| `boost-logs` | Member boost start, end and state changes |
| `server-logs` | Guild settings changes from Discord’s audit stream |
| `oracle-approval-logs` | Oracle staging, review, acknowledgement, claim and outcome from setup onward |

Message and voice sources exclude DMs, threads, protected IDs, Management and channels outside ordinary team visibility. Cached message content is limited to a clearly marked excerpt when it exceeds the field budget. Missing content displays as unavailable. Native voice transitions show `Unknown` unless a recent, unique Discord audit event proves the member, action and destination where applicable. Discord can group voice actions or omit the member ID. A moderator’s slash command records its invoking account directly. Voice events record metadata only.

The database at the existing `DATABASE_PATH` holds channel IDs, warning records, the approval audit cursor and duplicate-event claims. Event claims expire after 30 days. An unclear network outcome suppresses an automatic resend, so Discord downtime or a crash between the claim and delivery can leave a missing log. Check the service journal for error classes and Discord’s native audit log when reconciling. Set your private log retention policy before collecting message content. Access to retained Discord posts depends on keeping the category and channels private.

## Deployment after owner confirmation

1. In a separate test guild and with a staging Discord application token, use the same code and an isolated database. Configure the test guild ID, its protected category and child IDs, an ordinary team role, and the staging welcome/boost channel IDs. Use the previews and test events below before production. Never open a second Gateway connection with the production token.
2. In the existing Discord application’s Developer Portal, enable **Server Members Intent**. Oracle uses Guilds, Guild Members, Guild Messages, Guild Voice States and Guild Moderation events. **Message Content Intent** is optional for message text and uses Oracle’s existing `ENABLE_CHANNEL_HISTORY` setting. Keep the existing history and OAuth configuration.
3. Verify the bot has **View Audit Log** for administrative events. For setup it needs **Manage Channels** and the permissions it assigns in the new overwrites. For destination channels it needs **View Channel**, **Send Messages** and **Embed Links**, plus **Attach Files** for banners and existing exact review attachments. Keep **Read Message History** where needed. For enabled moderation commands, grant the individual **Ban Members**, **Kick Members**, **Moderate Members** and **Move Members** permissions as appropriate. Voice operations also require **Connect** in source and destination. Put the bot’s top role above the intended moderation targets. Do not grant Administrator or Manage Roles. Bootstrap **Manage Channels** only for the uses you authorize, including any existing Oracle channel management.
4. Append `DOD_COMMUNITY_ENABLED=true` to the **existing complete** GitHub production `DOD_ENV_FILE` secret at the approved enablement. Optionally set `DOD_MODERATOR_ROLE_ID` to the numeric ID of an already trusted moderation role. Leave it unset for administrator-only human log visibility. `DOD_WELCOME_CHANNEL_ID` defaults to `1582653945875013682` and `DOD_BOOST_CHANNEL_ID` to `1582975344300920863`. Verify both against Discord before enabling. If enabling the separate Developer approval feature from the base PR, keep `DISCORD_APPROVER_ROLE_IDS=1582651180969107466` as a distinct approval setting. Preserve the database path, secrets and all protected IDs. Keep a backup of the existing database.
5. Review the base UI PR first. Merging DOD changes to `main` runs `Deploy Delivery or Die to Oracle`. Inspect the run and confirm the existing `dod-discord` and `dod-mcp` services stay active and OAuth metadata works. This feature ships disabled by default. If needed, set `DOD_COMMUNITY_ENABLED=false` and redeploy the DOD service to disable it while retaining warnings and configuration.
6. With setup authorized, run `/dod-setup-logs` twice. Confirm the same 12 IDs return and verify the channels as an administrator, a trusted moderator if configured, and a normal team member. Use `/dod-preview-welcome` and `/dod-preview-boost` to check the supplied art on desktop and mobile and verify the onboarding links. Exercise join/leave, boost start/end, cached and uncached message edits/deletes, voice moves with and without evidence, the moderation role hierarchy, and a restart in staging. Use a test proposal to verify an attempted approval before acknowledgement is rejected and that Oracle reports the resulting audit events privately.

Reference behavior for the [Discord permission model](https://docs.discord.com/developers/topics/permissions), [channel creation](https://docs.discord.com/developers/resources/guild#create-guild-channel), [audit event merging](https://docs.discord.com/developers/resources/audit-log) and [Gateway intents](https://discordpy.readthedocs.io/en/stable/intents.html).
