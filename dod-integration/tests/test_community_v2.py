"""Offline Gateway, permission and SQLite checks for the Oracle community extension."""
import asyncio
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from dod import community, community_policy, community_store as store, config, queue

GUILD = 1582649271696629803
BOT = 300
DEV = 301
MOD = 302
BLOCKED = 400
BLOCKED_CHILD = 401
WELCOME = 1582653945875013682
BOOST = 1582975344300920863


def overwrite(subject, *, view):
    permission = discord.Permissions(view_channel=True).value
    return {'id': str(subject), 'type': 0, 'allow': str(permission if view else 0),
            'deny': str(0 if view else permission)}


def role(identifier, name, **permissions):
    return {'id': str(identifier), 'name': name, 'permissions': str(discord.Permissions(**permissions).value),
            'position': 1, 'color': 0, 'hoist': False, 'managed': False, 'mentionable': False}


def channel(identifier, name, kind=0, parent=None, overwrites=()):
    return {'id': str(identifier), 'name': name, 'type': kind, 'position': 1,
            'bitrate': 64000, 'user_limit': 0,
            'parent_id': str(parent) if parent else None, 'permission_overwrites': list(overwrites)}


class CommunityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(config.CFG, db=str(Path(tmp.name) / 'oracle.sqlite3'), discord_guild=GUILD,
                           community_welcome_id=WELCOME, community_boost_id=BOOST, community_moderator_role_id=MOD,
                           blocked_category_ids=frozenset({BLOCKED}), blocked_channel_ids=frozenset({BLOCKED_CHILD}))
        for module in (community, queue):
            patcher = patch.object(module, 'CFG', self.cfg)
            patcher.start()
            self.addCleanup(patcher.stop)
        client = discord.Client(intents=discord.Intents.default())
        self.guild = discord.Guild(state=client._connection, data={
            'id': str(GUILD), 'owner_id': '5', 'member_count': 42, 'premium_subscription_count': 7,
            'roles': [
                role(GUILD, '@everyone', view_channel=True, read_message_history=True, connect=True),
                role(DEV, 'Developer'), role(MOD, 'Moderator', moderate_members=True)],
            'channels': [channel(1, 'Team HQ', 4), channel(WELCOME, 'welcome', parent=1),
                         channel(BOOST, 'server-boosts', parent=1), channel(BLOCKED, 'Administrations', 4),
                         channel(BLOCKED_CHILD, 'moved-records', parent=1),
                         channel(8, 'private-team', 4), channel(9, 'inside-private', parent=8),
                         channel(10, 'Lobby', 2, 1), channel(11, 'Testing', 2, 1)],
        })
        self.bot = SimpleNamespace(user=SimpleNamespace(id=BOT), get_guild=lambda g: self.guild if g == GUILD else None,
                                   intents=SimpleNamespace(message_content=False))
        self.cog = community.Community(self.bot)

    def text(self, identifier, name, parent, overwrites, kind=0):
        return discord.TextChannel(state=self.guild._state, guild=self.guild,
                                   data=channel(identifier, name, kind, parent, overwrites))

    def category(self, identifier, name, overwrites):
        return discord.CategoryChannel(state=self.guild._state, guild=self.guild,
                                       data=channel(identifier, name, 4, None, overwrites))

    def preview_interaction(self):
        user = SimpleNamespace(id=12, premium_since=discord.utils.utcnow(),
                               display_avatar=SimpleNamespace(with_size=lambda _: 'https://cdn.discordapp.com/avatar.png'))
        return SimpleNamespace(id=1001, guild=self.guild, user=user,
                               response=SimpleNamespace(defer=AsyncMock(), is_done=Mock(return_value=True),
                                                        send_message=AsyncMock()),
                               edit_original_response=AsyncMock(),
                               followup=SimpleNamespace(send=AsyncMock()))

    async def test_welcome_and_boost_previews_finish_original_ephemeral_response(self):
        inter = self.preview_interaction()
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)):
            for kind, filename in (('welcome', 'welcome_banner.png'), ('boost', 'boost_banner.png')):
                await self.cog.preview(inter, kind)
                self.assertEqual(inter.response.defer.await_args.kwargs,
                                 {'ephemeral': True, 'thinking': True})
                payload = inter.edit_original_response.await_args.kwargs
                self.assertEqual(payload['embed'].image.url, f'attachment://{filename}')
                self.assertEqual(payload['attachments'][0].filename, filename)
                self.assertTrue(payload['attachments'][0].fp.closed)
                self.assertEqual(payload['allowed_mentions'].to_dict(), {'parse': []})
        self.assertEqual(inter.edit_original_response.await_count, 2)
        inter.followup.send.assert_not_awaited()

    async def test_preview_uses_interaction_guild_and_tolerates_missing_member_avatar(self):
        inter = self.preview_interaction()
        inter.user = SimpleNamespace(id=12)
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)):
            await self.cog.preview(inter, 'welcome')
            self.assertIsNone(inter.edit_original_response.await_args.kwargs['embed'].thumbnail.url)
            await self.cog.preview(inter, 'boost')
        self.assertEqual(inter.edit_original_response.await_count, 2)

    async def test_boost_preview_succeeds_with_unavailable_boost_metadata(self):
        class UnavailableBoostGuild:
            id = GUILD

            @property
            def premium_subscription_count(self):
                raise TypeError('Discord count unavailable')

        class UnavailableBoostMember:
            id = 12
            display_avatar = None

            @property
            def premium_since(self):
                raise TypeError('Discord boost date unavailable')

        inter = self.preview_interaction()
        inter.guild = UnavailableBoostGuild()
        inter.user = UnavailableBoostMember()
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)):
            await self.cog.preview(inter, 'boost')
        embed = inter.edit_original_response.await_args.kwargs['embed']
        self.assertEqual(embed.image.url, 'attachment://boost_banner.png')
        self.assertEqual(embed.fields, [])
        inter.followup.send.assert_not_awaited()

    async def test_missing_preview_artwork_finishes_with_private_error(self):
        inter = self.preview_interaction()
        with tempfile.TemporaryDirectory() as missing, patch.object(community, 'ASSETS', Path(missing)), \
             patch.object(self.cog, 'admin', AsyncMock(return_value=True)):
            await self.cog.preview(inter, 'welcome')
        payload = inter.edit_original_response.await_args.kwargs
        self.assertIn('artwork', payload['content'])
        self.assertEqual(payload['attachments'], [])
        self.assertEqual(payload['allowed_mentions'].to_dict(), {'parse': []})

    async def test_unexpected_render_type_error_finishes_without_exposing_details(self):
        inter = self.preview_interaction()
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)), \
             patch.object(community, 'announcement', side_effect=TypeError('private render details')), \
             self.assertLogs(community.LOGGER, 'WARNING') as logs:
            await self.cog.preview(inter, 'welcome')
        self.assertIn('artwork or member details', inter.edit_original_response.await_args.kwargs['content'])
        self.assertIn('stage=render error=TypeError', '\n'.join(logs.output))
        self.assertNotIn('private render details', '\n'.join(logs.output))

    async def test_failed_preview_upload_replaces_thinking_with_private_error(self):
        inter = self.preview_interaction()
        inter.edit_original_response.side_effect = [OSError('upload failed'), None]
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)):
            await self.cog.preview(inter, 'boost')
        self.assertEqual(inter.edit_original_response.await_count, 2)
        self.assertIn('upload failed', inter.edit_original_response.await_args.kwargs['content'])
        inter.followup.send.assert_not_awaited()

    async def test_preview_followup_failure_is_logged_without_leaking_exception_text(self):
        inter = self.preview_interaction()
        inter.edit_original_response.side_effect = OSError('private upload details')
        inter.followup.send.side_effect = OSError('private followup details')
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)), \
             self.assertLogs(community.LOGGER, 'WARNING') as logs:
            await self.cog.preview(inter, 'welcome')
        joined = '\n'.join(logs.output)
        self.assertIn('stage=upload error=OSError', joined)
        self.assertIn('stage=error_followup error=OSError', joined)
        self.assertNotIn('private upload details', joined)
        self.assertNotIn('private followup details', joined)

    async def test_preview_uses_ephemeral_followup_if_error_edit_fails(self):
        inter = self.preview_interaction()
        inter.edit_original_response.side_effect = OSError('upload unavailable')
        with patch.object(self.cog, 'admin', AsyncMock(return_value=True)):
            await self.cog.preview(inter, 'boost')
        self.assertEqual(inter.followup.send.await_count, 1)
        self.assertTrue(inter.followup.send.await_args.kwargs['ephemeral'])
        self.assertEqual(inter.followup.send.await_args.kwargs['allowed_mentions'].to_dict(), {'parse': []})

    async def test_preview_acknowledgement_and_authorization_errors_respond_privately(self):
        inter = self.preview_interaction()
        inter.response.defer.side_effect = OSError('ack failed')
        inter.response.is_done.return_value = False
        await self.cog.preview(inter, 'welcome')
        self.assertTrue(inter.response.send_message.await_args.kwargs['ephemeral'])
        inter = self.preview_interaction()
        with patch.object(self.cog, 'admin', AsyncMock(return_value=False)):
            await self.cog.preview(inter, 'boost')
        self.assertIn('administrator', inter.edit_original_response.await_args.kwargs['content'])

    async def test_setup_creates_exactly_twelve_private_channels_and_reuses_ids(self):
        guild = self.guild
        overwrites = [overwrite(GUILD, view=False), overwrite(MOD, view=True)]
        category = self.category(200, 'Management', overwrites)
        channel_list = list(guild.channels)
        bot_member = type('BotMember', (), {'guild_permissions': discord.Permissions(manage_channels=True)})()
        async def create_category(*args, **kwargs):
            channel_list.append(category)
            return category
        async def create_text(name, **kwargs):
            self.assertEqual(kwargs['category'].id, category.id)
            self.assertFalse(kwargs['overwrites'][guild.default_role].view_channel)
            self.assertTrue(kwargs['overwrites'][guild.get_role(MOD)].view_channel)
            made = self.text(len(channel_list) + 500, name, 200, overwrites)
            channel_list.append(made)
            return made
        with patch.object(discord.Guild, 'fetch_member', AsyncMock(return_value=bot_member)), \
             patch.object(discord.Guild, 'fetch_roles', AsyncMock(return_value=guild.roles)), \
             patch.object(discord.Guild, 'fetch_channels', AsyncMock(side_effect=lambda: channel_list.copy())), \
             patch.object(discord.Guild, 'fetch_channel', AsyncMock(return_value=category)), \
             patch.object(discord.Guild, 'create_category', AsyncMock(side_effect=create_category)) as categories, \
             patch.object(discord.Guild, 'create_text_channel', AsyncMock(side_effect=create_text)) as texts:
            first = await self.cog.ensure_logs(guild)
            second = await community.Community(self.bot).ensure_logs(guild)
        self.assertEqual(first, second)
        self.assertEqual(set(first), set(community.LOGS))
        self.assertEqual(texts.await_count, 12)
        self.assertEqual(categories.await_count, 1)
        self.assertEqual(store.routes(GUILD), (200, first))

    async def test_existing_public_or_overexposed_management_stops_setup(self):
        for entries in ([], [overwrite(GUILD, view=False), overwrite(DEV, view=True)]):
            category = self.category(200, 'Management', entries)
            bot_member = type('BotMember', (), {'guild_permissions': discord.Permissions(manage_channels=True)})()
            with patch.object(discord.Guild, 'fetch_member', AsyncMock(return_value=bot_member)), \
                 patch.object(discord.Guild, 'fetch_roles', AsyncMock(return_value=self.guild.roles)), \
                 patch.object(discord.Guild, 'fetch_channels', AsyncMock(return_value=[category])), \
                 patch.object(discord.Guild, 'create_text_channel', AsyncMock()) as create:
                with self.assertRaises(PermissionError):
                    await self.cog.ensure_logs(self.guild)
                create.assert_not_awaited()

    async def test_destination_rejects_public_drift_moved_channels_and_announcements(self):
        private = [overwrite(GUILD, view=False)]
        category = self.category(200, 'Management', private)
        store.save_routes(GUILD, 200, {'member-logs': 201})
        candidates = [
            (self.text(201, 'member-logs', 200, private), True),
            (self.text(201, 'member-logs', 200, private + [overwrite(DEV, view=True)]), False),
            (self.text(201, 'member-logs', 1, private), False),
            (self.text(201, 'member-logs', 200, private, kind=5), False),
        ]
        for destination, expected in candidates:
            with patch.object(discord.Guild, 'fetch_channel', AsyncMock(side_effect=[category, destination])):
                self.assertEqual(bool(await self.cog.destination(self.guild, 'member-logs')), expected)

    async def test_duplicate_welcome_and_boost_use_actual_artwork_without_pings(self):
        now = discord.utils.utcnow()
        member = SimpleNamespace(guild=self.guild, id=123, bot=False, joined_at=now, premium_since=now,
                                 mention='<@123>', display_avatar=SimpleNamespace(with_size=lambda _: 'https://cdn.discordapp.com/avatar.png'))
        before = SimpleNamespace(premium_since=None, roles=[], nick=None)
        member.roles = []
        member.nick = None
        with patch.object(discord.Guild, 'fetch_channel', AsyncMock(side_effect=self.guild.get_channel)), \
             patch.object(discord.TextChannel, 'send', AsyncMock()) as send:
            await asyncio.gather(self.cog.on_member_join(member), self.cog.on_member_join(member))
            restarted = community.Community(self.bot)
            await restarted.on_member_join(member)
            await restarted.on_member_update(before, member)
            await restarted.on_member_update(before, member)
        self.assertEqual(send.await_count, 2)
        welcome, boost = (call.kwargs for call in send.await_args_list)
        self.assertEqual(welcome['embed'].image.url, 'attachment://welcome_banner.png')
        self.assertEqual(welcome['embed'].fields[0].value, '42')
        self.assertEqual(len(welcome['view'].children), 4)
        self.assertEqual(boost['embed'].image.url, 'attachment://boost_banner.png')
        self.assertEqual(boost['embed'].fields[0].value, '7')
        self.assertEqual(welcome['allowed_mentions'].to_dict(), {'parse': []})
        for asset, _ in community.ART.values():
            self.assertTrue((community.ASSETS / asset).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))

    async def test_message_content_availability_and_source_exclusion(self):
        cog = self.cog
        cog.log = AsyncMock()
        cached = SimpleNamespace(author=SimpleNamespace(id=7), content='A cached message')
        await cog.deleted_message(GUILD, WELCOME, 55, cached)
        fields = cog.log.await_args.args[2].to_dict()['fields']
        self.assertEqual(fields[-1]['value'], 'Unavailable')
        self.bot.intents.message_content = True
        await cog.deleted_message(GUILD, WELCOME, 56, cached)
        self.assertEqual(cog.log.await_args.args[2].fields[-1].value, 'A cached message')
        for guild_id, channel_id in ((None, WELCOME), (4, WELCOME), (GUILD, BLOCKED_CHILD), (GUILD, 9)):
            await cog.deleted_message(guild_id, channel_id, 57, cached)
        self.assertEqual(cog.log.await_count, 2)
        raw = SimpleNamespace(guild_id=GUILD, channel_id=WELCOME, message_id=58, cached_message=None,
                              data={'edited_timestamp': '2026-01-01T00:00:00Z', 'content': 'New content'})
        await cog.on_raw_message_edit(raw)
        fields = {f.name: f.value for f in cog.log.await_args.args[2].fields}
        self.assertEqual(fields['Before'], 'Unavailable')
        self.assertEqual(fields['After'], 'New content')

    async def test_voice_join_move_leave_and_uncertain_actor(self):
        self.cog.log = AsyncMock()
        self.cog.voice_audit = AsyncMock(return_value=None)
        member = SimpleNamespace(id=7, guild=self.guild, bot=False)
        lobby, testing = map(self.guild.get_channel, (10, 11))
        def state(where):
            return SimpleNamespace(channel=where, mute=False, deaf=False)
        for a, b in ((None, lobby), (lobby, testing), (lobby, testing), (testing, None)):
            await self.cog.on_voice_state_update(member, state(a), state(b))
        logs = self.cog.log.await_args_list
        self.assertEqual([record.args[1] for record in logs],
                         ['voice-join-leave-logs', 'voice-move-logs', 'voice-join-leave-logs'])
        self.assertEqual({field.name: field.value for field in logs[1].args[2].fields}['Actor ID'], 'Unknown')

    async def test_approval_observation_has_no_payload_and_stays_gated(self):
        queue.enqueue('jira_create', {'summary': 'before setup'}, 'mcp')
        store.save_routes(GUILD, 200, {'oracle-approval-logs': 201})
        proposal = queue.enqueue('jira_create', {'summary': 'private exact text'}, 'mcp')
        self.assertIsNone(queue.claim(proposal, 'discord:5'))
        row = queue.get(proposal)
        self.assertTrue(queue.mark_shown(proposal, 'discord:5', queue.payload_digest(row['payload'])))
        self.assertTrue(queue.confirm_review(proposal, 'discord:5'))
        self.assertIsNotNone(queue.claim(proposal, 'discord:5'))
        queue.finish(proposal, 'approved', 'private result')
        self.cog.log = AsyncMock(return_value=True)
        await self.cog.approval_feed()
        self.assertEqual(self.cog.log.await_count, 5)
        self.assertNotIn('private', str([call.args[2].to_dict() for call in self.cog.log.await_args_list]))
        self.assertEqual(store.pending_audit(GUILD), [])

    async def test_warning_and_voice_deduplication_persist(self):
        first = store.warn(GUILD, 9, 8, 'first reason', 123)
        self.assertEqual(store.warn(GUILD, 9, 8, 'first reason', 123), first)
        self.assertTrue(store.new_voice_edge(GUILD, 7, (1, 2)))
        self.assertFalse(store.new_voice_edge(GUILD, 7, (1, 2)))
        self.assertTrue(store.new_voice_edge(GUILD, 7, (2, 1)))
        self.assertTrue(store.new_voice_edge(GUILD, 7, (1, 2)))

    async def test_moderation_entry_point_denies_unprivileged_user_and_bans_without_purging(self):
        member = SimpleNamespace(id=9, guild=self.guild, voice=None, top_role=1,
                                 guild_permissions=discord.Permissions())
        actor = SimpleNamespace(id=8, guild=self.guild, top_role=2, is_timed_out=lambda: False,
                                guild_permissions=discord.Permissions(ban_members=True))
        bot = SimpleNamespace(id=BOT, guild=self.guild, top_role=3,
                              guild_permissions=discord.Permissions(ban_members=True))
        member.ban = AsyncMock()
        interaction = SimpleNamespace(id=50, guild=self.guild, channel=self.guild.get_channel(WELCOME), user=actor,
                                      permissions=discord.Permissions(), response=SimpleNamespace(defer=AsyncMock()))
        self.cog.reply = AsyncMock()
        self.cog.destination = AsyncMock(return_value=True)
        self.cog.log = AsyncMock(return_value=True)
        with patch.object(discord.Guild, 'fetch_member', AsyncMock(side_effect=[actor, member, bot])):
            await self.cog.moderate(interaction, member, 'ban', 'test reason')
            member.ban.assert_not_awaited()
            interaction.permissions.ban_members = True
            await self.cog.moderate(interaction, member, 'ban', 'test reason')
        self.assertEqual(member.ban.await_args.kwargs['delete_message_seconds'], 0)
        self.assertEqual(self.cog.log.await_args.args[1], 'moderation-logs')
        member.top_role = 2
        self.assertFalse(community_policy.moderation_allowed(self.guild, actor, member, bot, 'ban_members'))

    async def test_existing_bot_registers_both_approval_and_community_commands(self):
        with patch.object(config, 'CFG', replace(self.cfg, discord_token='test', community_enabled=True)):
            from dod import discord_bot
        # Another test may already have imported this module. Exercise the actual setup hook.
        with patch.object(community.Community, 'cog_load', AsyncMock()), \
             patch.object(discord_bot, 'CFG', replace(self.cfg, community_enabled=True)):
            try:
                await discord_bot.bot.setup_hook()
                names = {command.name for command in discord_bot.bot.tree.get_commands()}
                self.assertTrue({'review', 'approve', 'reject', 'dod-setup-logs', 'dod-warn',
                                 'dod-ban', 'dod-kick', 'dod-timeout', 'dod-move', 'dod-disconnect'} <= names)
            finally:
                await discord_bot.bot.unload_extension('dod.community')

    async def test_direct_voice_commands_preserve_moderator_attribution_and_block_private_endpoints(self):
        member = SimpleNamespace(id=9, guild=self.guild, top_role=1, guild_permissions=discord.Permissions(),
                                 voice=SimpleNamespace(channel=self.guild.get_channel(10)), move_to=AsyncMock())
        actor = SimpleNamespace(id=8, guild=self.guild, top_role=2, is_timed_out=lambda: False,
                                guild_permissions=discord.Permissions(move_members=True))
        bot = SimpleNamespace(id=BOT, guild=self.guild, top_role=3,
                              guild_permissions=discord.Permissions(move_members=True))
        interaction = SimpleNamespace(id=60, guild=self.guild, channel=self.guild.get_channel(WELCOME), user=actor,
                                      permissions=discord.Permissions(move_members=True),
                                      response=SimpleNamespace(defer=AsyncMock()))
        self.cog.reply = AsyncMock()
        self.cog.destination = AsyncMock(return_value=True)
        self.cog.log = AsyncMock(return_value=True)
        lookup = {person.id: person for person in (actor, member, bot)}
        channel_perms = discord.Permissions(view_channel=True, connect=True, move_members=True)
        with patch.object(discord.Guild, 'fetch_member', AsyncMock(side_effect=lookup.get)), \
             patch.object(discord.Guild, 'fetch_channel', AsyncMock(side_effect=self.guild.get_channel)), \
             patch.object(discord.VoiceChannel, 'permissions_for', return_value=channel_perms):
            await self.cog.moderate(interaction, member, 'move', 'test move', destination=self.guild.get_channel(11))
            self.assertEqual(member.move_to.await_args.args[0].id, 11)
            fields = {field.name: field.value for field in self.cog.log.await_args.args[2].fields}
            self.assertEqual(fields['Actor ID'], '8')
            interaction.id = 61
            await self.cog.moderate(interaction, member, 'disconnect', 'test disconnect')
            self.assertIsNone(member.move_to.await_args.args[0])
            member.voice.channel = self.guild.get_channel(9)
            interaction.id = 62
            await self.cog.moderate(interaction, member, 'disconnect', 'protected')
            self.assertEqual(member.move_to.await_count, 2)


class AuditMatchTests(unittest.TestCase):
    def test_exact_unique_voice_target_required(self):
        now = discord.utils.utcnow()
        action = discord.AuditLogAction.member_move
        entry = SimpleNamespace(action=action, target=SimpleNamespace(id=7), user_id=99,
                                created_at=now + timedelta(seconds=2),
                                extra=SimpleNamespace(count=1, channel=SimpleNamespace(id=33)))
        match = community_policy.known_voice_actor
        self.assertIs(match([entry], action, 7, 33, now), entry)
        self.assertIsNone(match([entry, entry], action, 7, 33, now))
        self.assertIsNone(match([entry], action, 7, 34, now))
        self.assertIsNone(match([entry], action, 7, 33, now - timedelta(seconds=10)))
        entry.target = None
        self.assertIsNone(match([entry], action, 7, 33, now))
