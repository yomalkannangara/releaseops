"""Community extension loaded by the existing Oracle Discord Gateway bot."""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta
import logging
from pathlib import Path
import sqlite3
from uuid import uuid4

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import community_store as store
from .community_policy import (
    known_voice_actor, moderation_allowed, private_log_scope, public_source, trusted_moderator_role,
)
from .config import CFG

LOGGER = logging.getLogger(__name__)
ASSETS = Path(__file__).with_name('assets')
NO_MENTIONS = discord.AllowedMentions.none()
LOGS = (
    'message-delete-logs', 'message-edit-logs', 'voice-join-leave-logs',
    'voice-move-logs', 'admin-voice-logs', 'moderation-logs', 'member-logs',
    'role-logs', 'channel-logs', 'boost-logs', 'server-logs', 'oracle-approval-logs',
)
START_LINKS = {
    'Rules': 1582653948513353811,
    'Project overview': 1582653957405282376,
    'Roadmap': 1582653965072601098,
    'Gameplay design': 1582653992515805196,
}
ART = {
    'welcome': ('welcome_banner.png', 'Illustrated couriers at the Greenfield Town delivery depot'),
    'boost': ('boost_banner.png', 'Purple server boost banner with a courier overlooking the valley'),
}


def card(title, fields, color=0xE59826, *, at=None):
    embed = discord.Embed(title=title, color=color, timestamp=at or discord.utils.utcnow())
    for label, value in fields.items():
        text = 'Unavailable' if value is None else str(value) or '(empty)'
        # Prevent pasted Markdown from impersonating audit UI or embedding clickable links.
        text = discord.utils.escape_markdown(text, ignore_links=False)
        text = text.replace('@', '@\u200b').replace('<', '‹')
        if len(text) > 1000:
            text = text[:987] + '… (excerpt)'
        embed.add_field(name=label, value=text, inline=False)
    embed.set_footer(text='Delivery or Die • Oracle audit • UTC')
    return embed


def announcement(kind, member, *, preview=False, guild=None):
    guild = guild or getattr(member, 'guild', None)
    if guild is None:
        raise ValueError('Announcement guild is unavailable')
    who = 'Courier (preview)' if preview else member.mention
    embed = discord.Embed(timestamp=discord.utils.utcnow())
    view = None
    if kind == 'welcome':
        embed.title = '📦 Welcome aboard, Courier!'
        embed.color = 0xF7A52B
        embed.description = f'{who}, welcome to the Delivery or Die development server.'
        count = guild.member_count
        embed.add_field(name='Couriers on the server', value=f'{count:,}' if count is not None else 'Unavailable')
        embed.add_field(name='Your first route', value='Read the rules, get oriented, and join the gameplay discussion.', inline=False)
        if guild.id == 1582649271696629803:
            view = discord.ui.View()
            for label, channel_id in START_LINKS.items():
                view.add_item(discord.ui.Button(label=label, url=f'https://discord.com/channels/{guild.id}/{channel_id}'))
    else:
        embed.title = '💎 Server boost received!'
        embed.color = 0xAC49EE
        embed.description = f'Thank you, {who}, for boosting Delivery or Die and supporting the courier community.'
        try:
            count = guild.premium_subscription_count
            if isinstance(count, int) and count >= 0:
                embed.add_field(name='Server boosts', value=f'{count:,}')
        except (AttributeError, TypeError, ValueError):
            pass
        try:
            premium_since = getattr(member, 'premium_since', None)
            if isinstance(premium_since, datetime):
                embed.add_field(name='Boosting since', value=discord.utils.format_dt(premium_since, 'D'))
        except (AttributeError, TypeError, ValueError):
            pass
    avatar = getattr(member, 'display_avatar', None)
    if avatar is not None:
        try:
            embed.set_thumbnail(url=str(avatar.with_size(128)))
        except (AttributeError, TypeError, ValueError):
            pass
    embed.set_footer(text='Delivery or Die • Deliver. Survive. Thrive.')
    filename, description = ART[kind]
    embed.set_image(url=f'attachment://{filename}')
    return embed, discord.File(ASSETS / filename, description=description), view


class Community(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.setup_lock = asyncio.Lock()
        self.log_lock = asyncio.Lock()
        self.next_prune = 0

    async def cog_load(self):
        self.approval_feed.start()

    async def cog_unload(self):
        self.approval_feed.cancel()

    def guild_ok(self, guild):
        return guild is not None and guild.id == CFG.discord_guild

    def ordinary(self, channel):
        return self.bot.user is not None and public_source(channel, CFG, self.bot.user.id)

    def private(self, channel, guild):
        return private_log_scope(channel, guild, self.bot.user.id, CFG.community_moderator_role_id)

    async def destination(self, guild, name):
        if not self.guild_ok(guild) or not CFG.blocked_category_ids:
            return None
        category_id, channels = store.routes(guild.id)
        channel_id = channels.get(name)
        if not channel_id or not category_id:
            return None
        if {category_id, channel_id} & (CFG.blocked_category_ids | CFG.blocked_channel_ids):
            return None
        category = await guild.fetch_channel(category_id)
        channel = await guild.fetch_channel(channel_id)
        if (not isinstance(category, discord.CategoryChannel) or category.name.casefold() != 'management'
                or not isinstance(channel, discord.TextChannel) or channel.type != discord.ChannelType.text
                or channel.category_id != category.id
                or channel.name != name or not self.private(category, guild) or not self.private(channel, guild)):
            return None
        return channel

    async def log(self, guild, name, embed, key, *, ttl=30 * 86400, sources=()):
        if not self.guild_ok(guild):
            return False
        try:
            async with self.log_lock:
                target = await self.destination(guild, name)
                if target is None:
                    return False
                if any(not self.ordinary(guild.get_channel(channel_id)) for channel_id in sources):
                    return False
                if store.reserve(guild.id, f'{name}:{key}', ttl):
                    await target.send(embed=embed, allowed_mentions=NO_MENTIONS)
                return True
        except (discord.HTTPException, sqlite3.Error) as exc:
            LOGGER.warning('Oracle audit delivery stopped for %s (%s)', name, type(exc).__name__)
            return False

    async def publish_art(self, member, kind, identity):
        guild = member.guild
        if not self.guild_ok(guild):
            return
        channel_id = CFG.community_welcome_id if kind == 'welcome' else CFG.community_boost_id
        if channel_id in CFG.blocked_channel_ids or channel_id in CFG.blocked_category_ids:
            return
        try:
            channel = await guild.fetch_channel(channel_id)
            if not isinstance(channel, discord.TextChannel) or not self.ordinary(channel):
                return
            if store.reserve(guild.id, f'announcement:{kind}:{identity}'):
                embed, file, view = announcement(kind, member)
                with closing(file):
                    await channel.send(embed=embed, file=file, view=view, allowed_mentions=NO_MENTIONS)
        except (discord.HTTPException, sqlite3.Error, OSError) as exc:
            LOGGER.warning('Oracle %s announcement stopped (%s)', kind, type(exc).__name__)

    async def reply(self, inter, text):
        await inter.followup.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)

    async def admin(self, inter):
        if not self.guild_ok(inter.guild) or not inter.permissions.administrator:
            return False
        if inter.channel is None or not self.ordinary(inter.channel):
            return False
        try:
            actor = await inter.guild.fetch_member(inter.user.id)
            return actor.guild_permissions.administrator
        except discord.HTTPException:
            return False

    @app_commands.command(name='dod-setup-logs', description='Set up the private Oracle Management log channels')
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def setup_logs(self, inter: discord.Interaction):
        await inter.response.defer(ephemeral=True, thinking=True)
        if not await self.admin(inter):
            return await self.reply(inter, 'Use this command as a server administrator in an ordinary team channel.')
        async with self.setup_lock:
            try:
                channels = await self.ensure_logs(inter.guild)
            except PermissionError as exc:
                return await self.reply(inter, str(exc))
            except (discord.HTTPException, sqlite3.Error) as exc:
                LOGGER.warning('Oracle log setup stopped (%s)', type(exc).__name__)
                return await self.reply(inter, 'Setup stopped. Check bot permissions, then retry to reuse any channels already created.')
        await self.reply(inter, 'Verified 12 private log channels:\n' + '\n'.join(
            f'<#{channel_id}> · {channel_id}' for channel_id in channels.values()))

    async def ensure_logs(self, guild):
        if not self.guild_ok(guild) or not CFG.blocked_category_ids:
            raise PermissionError('Verify the configured guild and blocked Administration IDs before setup.')
        bot_member = await guild.fetch_member(self.bot.user.id)
        if not bot_member.guild_permissions.manage_channels or bot_member.guild_permissions.administrator:
            raise PermissionError('The bot needs Manage Channels for setup and must run without Administrator.')
        moderator = None
        if CFG.community_moderator_role_id:
            moderator = discord.utils.get(await guild.fetch_roles(), id=CFG.community_moderator_role_id)
            if not trusted_moderator_role(moderator):
                raise PermissionError('Configure a trusted moderator role with an existing moderation permission.')
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            bot_member: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True),
        }
        if moderator:
            overwrites[moderator] = discord.PermissionOverwrite(view_channel=True, read_message_history=True)
        visible = await guild.fetch_channels()
        matches = [c for c in visible if isinstance(c, discord.CategoryChannel) and c.name.casefold() == 'management']
        registered, _ = store.routes(guild.id)
        if len(matches) > 1 or (registered and (not matches or matches[0].id != registered)):
            raise PermissionError('The Management category is ambiguous or its saved ID has changed.')
        category = matches[0] if matches else None
        selected = {}
        if category:
            if (category.id in CFG.blocked_category_ids or category.id in CFG.blocked_channel_ids
                    or not self.private(category, guild)):
                raise PermissionError('The existing Management category is protected or grants access outside the trusted scope.')
            for name in LOGS:
                matches = [c for c in visible if getattr(c, 'category_id', None) == category.id and c.name == name]
                if not matches:
                    continue
                if (len(matches) != 1 or not isinstance(matches[0], discord.TextChannel)
                        or matches[0].type != discord.ChannelType.text
                        or matches[0].id in (CFG.blocked_channel_ids | CFG.blocked_category_ids)
                        or not self.private(matches[0], guild)):
                    raise PermissionError(f'Existing {name} is ambiguous, protected, or not private. Setup stopped.')
                selected[name] = matches[0].id
        else:
            category = await guild.create_category('Management', overwrites=overwrites, reason='Oracle private log setup')
        for name in LOGS:
            if name in selected:
                continue
            fresh = await guild.fetch_channel(category.id)
            if not isinstance(fresh, discord.CategoryChannel) or not self.private(fresh, guild):
                raise PermissionError('Management permissions changed during setup. Setup stopped.')
            channel = await guild.create_text_channel(name, category=fresh, overwrites=overwrites,
                                                      reason='Oracle private log setup')
            if not self.private(channel, guild) or channel.category_id != category.id:
                raise PermissionError('Discord did not return the expected private log channel. Setup stopped.')
            selected[name] = channel.id
        store.save_routes(guild.id, category.id, selected)
        return selected

    @app_commands.command(name='dod-preview-welcome', description='Preview the welcome banner privately')
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def preview_welcome(self, inter: discord.Interaction):
        await self.preview(inter, 'welcome')

    @app_commands.command(name='dod-preview-boost', description='Preview the boost banner privately')
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def preview_boost(self, inter: discord.Interaction):
        await self.preview(inter, 'boost')

    async def preview(self, inter, kind):
        try:
            await inter.response.defer(ephemeral=True, thinking=True)
        except Exception as exc:
            self.preview_failure(inter, kind, 'acknowledge', exc)
            try:
                if inter.response.is_done():
                    await self.preview_error(inter, kind, 'Preview could not be acknowledged. Please try again.')
                else:
                    await inter.response.send_message('Preview could not be acknowledged. Please try again.',
                                                      ephemeral=True, allowed_mentions=NO_MENTIONS)
            except Exception as reply_exc:
                self.preview_failure(inter, kind, 'acknowledge_error', reply_exc)
            return
        try:
            if not await asyncio.wait_for(self.admin(inter), timeout=8):
                return await self.preview_error(inter, kind, 'A server administrator in an ordinary team channel is required.')
        except Exception as exc:
            self.preview_failure(inter, kind, 'authorize', exc)
            return await self.preview_error(inter, kind, 'Preview authorization could not be checked. Please try again.')
        try:
            embed, file, view = announcement(kind, inter.user, preview=True, guild=inter.guild)
        except Exception as exc:
            self.preview_failure(inter, kind, 'render', exc)
            return await self.preview_error(inter, kind, 'Preview artwork or member details are unavailable. Please try again.')
        try:
            with closing(file):
                await asyncio.wait_for(inter.edit_original_response(
                    embed=embed, attachments=[file], view=view, allowed_mentions=NO_MENTIONS), timeout=20)
        except Exception as exc:
            self.preview_failure(inter, kind, 'upload', exc)
            await self.preview_error(inter, kind, 'Preview upload failed. Check the artwork and bot attachment permissions.')

    def preview_failure(self, inter, kind, stage, exc):
        LOGGER.warning('Oracle preview failure kind=%s stage=%s error=%s interaction=%s',
                       kind, stage, type(exc).__name__, getattr(inter, 'id', 'unknown'))

    async def preview_error(self, inter, kind, message):
        try:
            await asyncio.wait_for(inter.edit_original_response(
                content=message, embed=None, attachments=[], view=None,
                allowed_mentions=NO_MENTIONS), timeout=8)
            return
        except Exception as exc:
            self.preview_failure(inter, kind, 'error_edit', exc)
        try:
            await asyncio.wait_for(inter.followup.send(
                message, ephemeral=True, allowed_mentions=NO_MENTIONS), timeout=8)
        except Exception as exc:
            self.preview_failure(inter, kind, 'error_followup', exc)

    @tasks.loop(seconds=15)
    async def approval_feed(self):
        guild = self.bot.get_guild(CFG.discord_guild)
        if guild is None:
            return
        try:
            now = asyncio.get_running_loop().time()
            if now >= self.next_prune:
                store.prune(guild.id)
                self.next_prune = now + 3600
            for event in store.pending_audit(guild.id):
                embed = card(f'📋 Proposal #{event["proposal_id"]} · {event["event"].replace("_", " ").title()}',
                             {'Action': event['action'], 'Recorded actor': event['actor']},
                             0x4E8EDD, at=datetime.fromisoformat(event['at']))
                if not await self.log(guild, 'oracle-approval-logs', embed, f'approval:{event["id"]}'):
                    break
                store.advance_audit(guild.id, event['id'])
        except sqlite3.Error as exc:
            LOGGER.warning('Oracle approval log feed paused (%s)', type(exc).__name__)

    @approval_feed.before_loop
    async def wait_for_gateway(self):
        await self.bot.wait_until_ready()


    @commands.Cog.listener()
    async def on_member_join(self, member):
        if not self.guild_ok(member.guild) or not member.joined_at:
            return
        key = f'{member.id}:{member.joined_at.isoformat()}'
        if not member.bot:
            await self.publish_art(member, 'welcome', key)
        await self.log(member.guild, 'member-logs', card('📦 Member joined', {'Member ID': member.id},
                                                        0x36AC7A, at=member.joined_at), f'join:{key}')

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload):
        guild = self.bot.get_guild(payload.guild_id)
        await self.log(guild, 'member-logs', card('Member departed', {'Member ID': payload.user.id}),
                       f'departure:{payload.user.id}', ttl=10)

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if not self.guild_ok(after.guild):
            return
        if before.premium_since != after.premium_since:
            if not before.premium_since and after.premium_since and not after.bot:
                await self.publish_art(after, 'boost', f'{after.id}:{after.premium_since.isoformat()}')
            event_time = after.premium_since or before.premium_since
            await self.log(after.guild, 'boost-logs',
                           card('💎 Boost status changed', {'Member ID': after.id,
                                'Before': before.premium_since, 'After': after.premium_since,
                                'Server boost count': after.guild.premium_subscription_count}, 0xAC49EE),
                           f'boost:{after.id}:{event_time}:{bool(after.premium_since)}')
        old_roles = sorted(role.id for role in before.roles)
        new_roles = sorted(role.id for role in after.roles)
        if old_roles != new_roles or before.nick != after.nick:
            fields = {'Member ID': after.id, 'Roles added': ', '.join(map(str, sorted(set(new_roles) - set(old_roles)))),
                      'Roles removed': ', '.join(map(str, sorted(set(old_roles) - set(new_roles)))),
                      'Previous nickname': before.nick, 'Current nickname': after.nick}
            await self.log(after.guild, 'member-logs', card('Membership updated', fields),
                           f'member:{after.id}:{old_roles}:{new_roles}:{before.nick}:{after.nick}', ttl=10)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        await self.deleted_message(payload.guild_id, payload.channel_id, payload.message_id, payload.cached_message)

    async def deleted_message(self, guild_id, channel_id, message_id, cached):
        guild = self.bot.get_guild(guild_id) if guild_id == CFG.discord_guild else None
        if not guild or not self.ordinary(guild.get_channel(channel_id)):
            return
        if cached and cached.author.id == self.bot.user.id:
            return
        fields = {'Channel ID': channel_id, 'Message ID': message_id,
                  'Author ID': cached.author.id if cached else None, 'Deleted by': 'Unknown',
                  'Content': cached.content if cached and self.bot.intents.message_content else None}
        await self.log(guild, 'message-delete-logs', card('🗑 Message deleted', fields, 0xDF5459),
                       f'message:{message_id}', sources=(channel_id,))

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload):
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id == CFG.discord_guild else None
        if not guild or not self.ordinary(guild.get_channel(payload.channel_id)):
            return
        message_ids = sorted(payload.message_ids)
        await self.log(guild, 'message-delete-logs',
                       card('🗑 Bulk message deletion', {'Channel ID': payload.channel_id,
                            'Messages': len(message_ids), 'Content': 'See cached entries below where available.'}, 0xDF5459),
                       f'bulk:{message_ids}', sources=(payload.channel_id,))
        # Bound work for purges. Cache misses are covered by the batch count.
        for cached in payload.cached_messages[:10]:
            await self.deleted_message(payload.guild_id, payload.channel_id, cached.id, cached)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id == CFG.discord_guild else None
        if not guild or not self.ordinary(guild.get_channel(payload.channel_id)):
            return
        cached = payload.cached_message
        author_id = (payload.data.get('author') or {}).get('id')
        if str(author_id) == str(self.bot.user.id) or (cached and cached.author.id == self.bot.user.id):
            return
        stamp = payload.data.get('edited_timestamp')
        if not stamp:
            return  # Embeds and other background message refreshes are not user edits.
        if cached and cached.edited_at == discord.utils.parse_time(stamp) and 'content' not in payload.data:
            return
        read_content = self.bot.intents.message_content
        fields = {'Channel ID': payload.channel_id, 'Message ID': payload.message_id,
                  'Author ID': cached.author.id if cached else author_id,
                  'Before': cached.content if read_content and cached else None,
                  'After': payload.data.get('content') if read_content else None}
        embed = card('✏️ Message edited', fields, 0xEFB347)
        jump = f'https://discord.com/channels/{guild.id}/{payload.channel_id}/{payload.message_id}'
        embed.add_field(name='Message', value=f'[Open in Discord]({jump})', inline=False)
        await self.log(guild, 'message-edit-logs', embed, f'message:{payload.message_id}:{stamp}',
                       sources=(payload.channel_id,))

    async def voice_audit(self, guild, action, member, destination, happened, changed=None):
        if not guild.me or not guild.me.guild_permissions.view_audit_log:
            return None
        await asyncio.sleep(2)
        try:
            entries = [entry async for entry in guild.audit_logs(limit=10, action=action,
                       after=happened - timedelta(seconds=6))]
        except discord.HTTPException:
            return None
        return known_voice_actor(entries, action, member.id, destination, happened, changed=changed)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        guild = member.guild
        if not self.guild_ok(guild) or member.bot:
            return
        # Do not classify transitions involving a private or protected endpoint.
        endpoints = [channel for channel in (before.channel, after.channel) if channel]
        if not endpoints:
            return
        if any(not self.ordinary(channel) for channel in endpoints):
            # Store no protected IDs, including in the deduplication table.
            try:
                store.new_voice_edge(guild.id, member.id, None)
            except sqlite3.Error as exc:
                LOGGER.warning('Oracle voice state reset failed (%s)', type(exc).__name__)
            return
        old_id, new_id = getattr(before.channel, 'id', None), getattr(after.channel, 'id', None)
        source_ids = tuple(channel.id for channel in endpoints)
        changed = {flag: getattr(after, flag) for flag in ('mute', 'deaf')
                   if getattr(before, flag) != getattr(after, flag)}
        if old_id == new_id and not changed:
            return
        fingerprint = (old_id, new_id, tuple(changed.items()))
        # The last edge suppresses retries but preserves A→B→A→B.
        try:
            if not store.new_voice_edge(guild.id, member.id, fingerprint):
                return
        except sqlite3.Error as exc:
            LOGGER.warning('Oracle voice logging stopped (%s)', type(exc).__name__)
            return
        key = f'voice:{member.id}:{uuid4()}'
        happened = discord.utils.utcnow()
        fields = {'Member ID': member.id, 'From channel ID': old_id or 'Not connected',
                  'To channel ID': new_id or 'Not connected', 'Actor ID': 'Unknown'}
        if old_id != new_id:
            entry = None
            if old_id:
                action = discord.AuditLogAction.member_move if new_id else discord.AuditLogAction.member_disconnect
                entry = await self.voice_audit(guild, action, member, new_id, happened)
            if entry and not self.is_own_command(entry):
                fields['Actor ID'] = entry.user_id
                fields['Reason'] = entry.reason
                await self.log(guild, 'admin-voice-logs', card('🛡 Moderator voice action', fields, 0xD77633, at=happened),
                               f'entry:{entry.id}', sources=source_ids)
            category = 'voice-move-logs' if old_id and new_id else 'voice-join-leave-logs'
            title = '🔀 Voice channel moved' if old_id and new_id else '🔊 Voice joined' if new_id else '🔈 Voice left'
            await self.log(guild, category, card(title, fields, 0x36AC7A, at=happened), key, sources=source_ids)
        if changed:
            entry = await self.voice_audit(guild, discord.AuditLogAction.member_update, member, new_id, happened, changed)
            details = {**fields, 'Actor ID': entry.user_id if entry else 'Unknown',
                       'Server voice change': ', '.join(f'{name}: {value}' for name, value in changed.items()),
                       'Reason': entry.reason if entry else None}
            await self.log(guild, 'admin-voice-logs', card('🛡 Server mute or deafen updated', details, 0xD77633, at=happened),
                           f'entry:{entry.id}' if entry else key, sources=source_ids)

    def is_own_command(self, entry):
        return entry.user_id == self.bot.user.id and (entry.reason or '').startswith('Oracle slash interaction ')

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        guild = entry.guild
        if not self.guild_ok(guild) or self.is_own_command(entry):
            return
        fields = {'Target ID': getattr(entry.target, 'id', None), 'Actor ID': entry.user_id or 'Unknown',
                  'Reason': entry.reason}
        action = entry.action
        native_moderation = {discord.AuditLogAction.kick: 'Member kicked', discord.AuditLogAction.ban: 'Member banned',
                             discord.AuditLogAction.unban: 'Member unbanned',
                             discord.AuditLogAction.member_prune: 'Inactive members pruned'}
        if action == discord.AuditLogAction.member_update and hasattr(entry.after, 'timed_out_until'):
            fields['Until'] = entry.after.timed_out_until or 'Timeout removed'
            title, category = 'Member timeout changed', 'moderation-logs'
        elif action in native_moderation:
            title, category = native_moderation[action], 'moderation-logs'
        elif action in (discord.AuditLogAction.role_create, discord.AuditLogAction.role_delete,
                        discord.AuditLogAction.role_update):
            title, category = action.name.replace('_', ' ').title(), 'role-logs'
            for key in ('name', 'permissions'):
                if hasattr(entry.after, key) or hasattr(entry.before, key):
                    fields[f'{key.title()} before'] = getattr(entry.before, key, None)
                    fields[f'{key.title()} after'] = getattr(entry.after, key, None)
        elif action == discord.AuditLogAction.guild_update:
            title, category = 'Server settings updated', 'server-logs'
            for key in ('name', 'verification_level', 'description'):
                if hasattr(entry.after, key):
                    fields[f'{key.replace("_", " ").title()} before'] = getattr(entry.before, key, None)
                    fields[f'{key.replace("_", " ").title()} after'] = getattr(entry.after, key)
        else:
            return
        await self.log(guild, category, card(f'🛡 {title}', fields, at=entry.created_at), f'entry:{entry.id}')

    async def channel_event(self, action, before, after):
        states = [channel for channel in (before, after) if channel is not None]
        if not states or not all(self.ordinary(channel) for channel in states):
            return
        channel = after or before
        fields = {'Channel ID': channel.id, 'Actor ID': 'Unknown',
                  'Previous name': before.name if before else None, 'Current name': after.name if after else None,
                  'Previous category ID': getattr(before, 'category_id', None),
                  'Current category ID': getattr(after, 'category_id', None)}
        if before and after and before.overwrites != after.overwrites:
            fields['Permissions'] = 'Channel overwrites changed'
        key = f'{action}:{channel.id}:{fields}:{getattr(after, "position", None)}'
        await self.log(channel.guild, 'channel-logs', card(f'🗂 Channel {action}', fields), key, ttl=10)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.channel_event('created', None, channel)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.channel_event('deleted', channel, None)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        await self.channel_event('updated', before, after)


    async def moderate(self, inter, member, action, reason, *, minutes=None, destination=None):
        await inter.response.defer(ephemeral=True, thinking=True)
        permission = {'ban': 'ban_members', 'kick': 'kick_members', 'timeout': 'moderate_members',
                      'warn': 'moderate_members', 'move': 'move_members', 'disconnect': 'move_members'}[action]
        guild = inter.guild
        if (not self.guild_ok(guild) or not getattr(inter.permissions, permission)
                or not self.ordinary(inter.channel) or member.guild.id != guild.id):
            return await self.reply(inter, 'This action requires the corresponding moderation permission in the DOD guild.')
        voice_action = action in ('move', 'disconnect')
        category = 'admin-voice-logs' if voice_action else 'moderation-logs'
        try:
            if not await self.destination(guild, category):
                return await self.reply(inter, 'The private audit destination is unavailable. Set up or verify Management first.')
            actor = await guild.fetch_member(inter.user.id)
            target = await guild.fetch_member(member.id)
            bot_member = await guild.fetch_member(self.bot.user.id)
            if not moderation_allowed(guild, actor, target, bot_member, permission, warning=action == "warn"):
                return await self.reply(inter, 'Action denied by current permissions or role hierarchy.')
            source = target.voice.channel if target.voice else None
            if source and not self.ordinary(source):
                return await self.reply(inter, 'The target is connected to a protected or unverified voice channel.')
            if voice_action:
                channels = await self.voice_channels(guild, actor, bot_member, source, destination)
                if channels is None:
                    return await self.reply(inter, 'Voice action denied. Check the source, destination and Move Members permissions.')
                source, destination = channels
                if not target.voice or target.voice.channel.id != source.id:
                    return await self.reply(inter, 'The member changed voice channels. Retry with their current connection.')
            reason = reason.strip() or 'No reason supplied'
            audit_reason = f'Oracle slash interaction {inter.id}; actor {actor.id}; {reason}'
            fields = {'Member ID': target.id, 'Actor ID': actor.id, 'Reason': reason}
            if action == 'warn':
                fields['Warning ID'] = store.warn(guild.id, target.id, actor.id, reason, inter.id)
            else:
                if not store.reserve(guild.id, f'moderation-command:{inter.id}'):
                    return await self.reply(inter, 'This interaction was already received.')
                if action == 'ban':
                    await target.ban(delete_message_seconds=0, reason=audit_reason)
                elif action == 'kick':
                    await target.kick(reason=audit_reason)
                elif action == 'timeout':
                    await target.timeout(timedelta(minutes=minutes), reason=audit_reason)
                    fields['Minutes'] = minutes
                else:
                    await target.move_to(destination, reason=audit_reason)
                    fields['From channel ID'] = source.id
                    fields['To channel ID'] = destination.id if destination else 'Disconnected'
        except (discord.HTTPException, sqlite3.Error) as exc:
            LOGGER.warning('Oracle moderation action %s stopped (%s)', action, type(exc).__name__)
            return await self.reply(inter, 'Discord or the local audit store could not confirm the action. Check its state before retrying.')
        logged = await self.log(guild, category, card(f'🛡 {action.title()} · Oracle command', fields, 0xD77633),
                                f'command:{inter.id}')
        suffix = '' if logged else ' The private log destination was unavailable.'
        await self.reply(inter, f'{action.title()} recorded for member {target.id}.{suffix}')

    async def voice_channels(self, guild, actor, bot_member, source, destination):
        if source is None or (destination and (destination.guild.id != guild.id or destination.id == source.id)):
            return None
        endpoints = []
        for original in (source, destination):
            if original is None:
                continue
            channel = await guild.fetch_channel(original.id)
            if not self.ordinary(channel):
                return None
            for member in (actor, bot_member):
                perms = channel.permissions_for(member)
                if not (perms.view_channel and perms.move_members and perms.connect):
                    return None
            endpoints.append(channel)
        return endpoints[0], endpoints[1] if len(endpoints) == 2 else None

    @app_commands.command(name='dod-ban', description='Ban a member without deleting their messages')
    @app_commands.guild_only()
    @app_commands.default_permissions(ban_members=True)
    async def ban(self, inter: discord.Interaction, member: discord.Member,
                  reason: app_commands.Range[str, 1, 320] = 'No reason supplied'):
        await self.moderate(inter, member, 'ban', reason)

    @app_commands.command(name='dod-kick', description='Kick a member from this server')
    @app_commands.guild_only()
    @app_commands.default_permissions(kick_members=True)
    async def kick(self, inter: discord.Interaction, member: discord.Member,
                   reason: app_commands.Range[str, 1, 320] = 'No reason supplied'):
        await self.moderate(inter, member, 'kick', reason)

    @app_commands.command(name='dod-timeout', description='Time out a member for up to 28 days')
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def timeout(self, inter: discord.Interaction, member: discord.Member,
                      minutes: app_commands.Range[int, 1, 40320],
                      reason: app_commands.Range[str, 1, 320] = 'No reason supplied'):
        await self.moderate(inter, member, 'timeout', reason, minutes=minutes)

    @app_commands.command(name='dod-warn', description='Record a private, persistent member warning')
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def warn(self, inter: discord.Interaction, member: discord.Member,
                   reason: app_commands.Range[str, 1, 320]):
        await self.moderate(inter, member, 'warn', reason)

    @app_commands.command(name='dod-move', description='Move a member between ordinary team voice channels')
    @app_commands.guild_only()
    @app_commands.default_permissions(move_members=True)
    async def move(self, inter: discord.Interaction, member: discord.Member, destination: discord.VoiceChannel,
                   reason: app_commands.Range[str, 1, 320] = 'No reason supplied'):
        await self.moderate(inter, member, 'move', reason, destination=destination)

    @app_commands.command(name='dod-disconnect', description='Disconnect a member from an ordinary team voice channel')
    @app_commands.guild_only()
    @app_commands.default_permissions(move_members=True)
    async def disconnect(self, inter: discord.Interaction, member: discord.Member,
                         reason: app_commands.Range[str, 1, 320] = 'No reason supplied'):
        await self.moderate(inter, member, 'disconnect', reason)


async def setup(bot):
    await bot.add_cog(Community(bot))
