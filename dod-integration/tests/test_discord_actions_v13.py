"""Offline Discord policy tests: python -m unittest discover -s tests."""
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
try:
    import dotenv
except ImportError:
    sys.modules['dotenv'] = types.SimpleNamespace(load_dotenv=lambda *_: None)
try:
    import httpx
except ImportError:
    class HTTPError(Exception): pass
    class Client:
        def __init__(self, **_): pass
        def close(self): pass
    sys.modules['httpx'] = types.SimpleNamespace(HTTPError=HTTPError, Client=Client)

from dod import discord_actions as actions
from dod.history_policy import HistoryPolicy, resolve_channel_reference

GID = 1582649271696629803
EVERY = {'id': str(GID), 'name': '@everyone', 'permissions': str((1 << 10) | (1 << 16))}
DEV = {'id': '222222222222222222', 'name': 'Developer', 'permissions': '0'}
ROLES = [EVERY, DEV]
TEAM = {'id': '333333333333333333', 'guild_id': str(GID), 'name': 'Team HQ', 'type': 4, 'permission_overwrites': []}
ADMIN = {'id': '444444444444444444', 'guild_id': str(GID), 'name': 'Administrations', 'type': 4, 'permission_overwrites': []}
FUTURE = {'id': '888888888888888888', 'guild_id': str(GID), 'name': 'Sound Design', 'type': 4, 'permission_overwrites': []}
NORMAL = {'id': '555555555555555555', 'guild_id': str(GID), 'parent_id': TEAM['id'],
          'name': 'general', 'type': 0, 'permission_overwrites': []}
FUTURE_CHANNEL = dict(NORMAL, id='999999999999999998', parent_id=FUTURE['id'], name='audio-planning')
BLOCKED = {'id': '666666666666666666', 'guild_id': str(GID), 'parent_id': ADMIN['id'],
           'name': 'general', 'type': 0, 'permission_overwrites': []}
BOTID = '777777777777777777'
BLOCKED_ID = frozenset({int(ADMIN['id'])})

def policy(**changes):
    values = dict(mode='all_except', allowed_channel_ids=frozenset(), blocked_channel_ids=frozenset({int(BLOCKED['id'])}),
                  blocked_category_ids=BLOCKED_ID, guild_id=GID)
    values.update(changes)
    return HistoryPolicy(**values)

class PolicyTests(unittest.TestCase):
    def test_future_public_category_and_channel_are_allowed(self):
        policy().authorize(FUTURE_CHANNEL, [TEAM, ADMIN, FUTURE, BLOCKED], ROLES, BOTID)

    def test_normal_and_blocked_category_even_after_rename(self):
        policy().authorize(NORMAL, [TEAM, ADMIN], ROLES, BOTID)
        with self.assertRaises(PermissionError):
            policy().authorize(dict(BLOCKED, name='ordinary'), [TEAM, dict(ADMIN, name='Team HQ')], ROLES, BOTID)
        with self.assertRaises(PermissionError):
            policy().authorize(dict(BLOCKED, id='999999999999999997'),
                               [TEAM, ADMIN], ROLES, BOTID)
        with self.assertRaises(PermissionError):
            policy().authorize(dict(BLOCKED, parent_id=FUTURE['id'], name='audio-archive'),
                               [FUTURE], ROLES, BOTID)

    def test_blocked_child_and_private_channel(self):
        with self.assertRaises(PermissionError):
            policy(blocked_channel_ids=frozenset({int(NORMAL['id'])})).authorize(NORMAL, [TEAM], ROLES, BOTID)
        private = dict(NORMAL, permission_overwrites=[{'id': DEV['id'], 'type': 0,
                                                       'allow': '0', 'deny': str(1 << 10)}])
        with self.assertRaises(PermissionError):
            policy().authorize(private, [TEAM], ROLES, BOTID)
        with self.assertRaises(PermissionError):
            policy(blocked_channel_ids=frozenset()).authorize(NORMAL, [TEAM, ADMIN, BLOCKED], ROLES, BOTID)

    def test_disallowed_guild_dm_and_private_category(self):
        other = dict(NORMAL, guild_id='999999999999999999')
        dm = dict(NORMAL, type=1)
        private_cat = dict(FUTURE, name='Staff Only')
        for channel, categories in ((other, [TEAM]), (dm, [TEAM]),
                                    (FUTURE_CHANNEL, [private_cat])):
            with self.subTest(channel=channel):
                with self.assertRaises(PermissionError):
                    policy().authorize(channel, categories, ROLES, BOTID)

    def test_future_category_requires_ordinary_role_visibility(self):
        deny = [{'id': str(GID), 'type': 0, 'allow': '0', 'deny': str(1 << 10)}]
        with self.assertRaises(PermissionError):
            policy().authorize(FUTURE_CHANNEL, [dict(FUTURE, permission_overwrites=deny)], ROLES, BOTID)
        admin_roles = [EVERY, dict(DEV, permissions=str(1 << 3))]
        with self.assertRaises(PermissionError):
            policy().authorize(FUTURE_CHANNEL, [FUTURE], admin_roles, BOTID)

    def test_every_protected_child_id_must_be_recorded(self):
        voice_child = dict(BLOCKED, id='999999999999999996', type=2)
        with self.assertRaises(PermissionError):
            policy().validate_protected_children([ADMIN, voice_child])

    def test_administrations_category_id_must_be_configured(self):
        with self.assertRaises(PermissionError):
            policy(blocked_category_ids=frozenset({int(TEAM['id'])})).authorize(
                FUTURE_CHANNEL, [ADMIN, FUTURE], ROLES, BOTID)

    def test_duplicate_name_requires_stable_id(self):
        twin = dict(NORMAL, id='999999999999999999')
        with self.assertRaises(ValueError):
            resolve_channel_reference('general', [NORMAL, twin], GID)
        self.assertEqual(resolve_channel_reference(NORMAL['id'], [NORMAL, twin], GID)['id'], NORMAL['id'])

class ActionTests(unittest.TestCase):
    def setUp(self):
        fake = types.SimpleNamespace(discord_actions_enabled=True, history_enabled=True,
            history_mode='all_except', discord_guild=GID, discord_token='fake',
            allowed_channel_ids=frozenset(), blocked_channel_ids=frozenset({int(BLOCKED['id'])}),
            blocked_category_ids=BLOCKED_ID, approval_channel_id=int(NORMAL['id']))
        self.config_patch = patch.object(actions, 'CFG', fake)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.channels = [TEAM, ADMIN, NORMAL, BLOCKED]
        self.calls = []
        self.action = actions.DiscordActions()
        def respond(method, path, **kwargs):
            self.calls.append((method, path, kwargs))
            if path == '/users/@me': return {'id': BOTID}
            if path == f'/guilds/{GID}/channels' and method == 'GET': return self.channels
            if path == f'/guilds/{GID}/roles' and method == 'GET': return ROLES
            if method == 'GET' and '/messages/' in path:
                return {'id': '999999999999999999', 'author': {'id': BOTID}}
            if method == 'POST' and path.endswith('/messages'): return {'id': '999999999999999999'}
            if method == 'POST' and path.endswith('/channels'):
                return {'id': '999999999999999999', 'name': kwargs['json']['name']}
            if method == 'PATCH' and '/messages/' in path: return {'id': '999999999999999999'}
            if method == 'PATCH' and path.endswith((NORMAL['id'], FUTURE_CHANNEL['id'])):
                return {'id': path.rsplit('/', 1)[-1], 'name': kwargs['json']['name']}
            raise AssertionError(f'Unexpected API operation: {method} {path}')
        self.action._call = respond

    def writes(self):
        return [(m, p) for m, p, _ in self.calls if m in ('POST', 'PATCH', 'DELETE')]

    def test_normal_create_send_edit_rename_and_list(self):
        self.assertEqual([c['id'] for c in self.action.list_channels()], [NORMAL['id']])
        self.assertEqual(self.action.create_channel('jira-approvals', TEAM['id'])['name'], 'jira-approvals')
        self.assertEqual(self.action.send_message(NORMAL['id'], 'hello')['status'], 'sent')
        self.assertEqual(self.action.edit_message(NORMAL['id'], '999999999999999999', 'changed')['status'], 'edited')
        self.assertEqual(self.action.rename_channel(NORMAL['id'], 'new-name')['status'], 'renamed')
        sent = next(kw for method, path, kw in self.calls if method == 'POST' and path.endswith('/messages'))
        self.assertEqual(sent['json']['allowed_mentions'], {'parse': []})

    def test_future_public_category_create_send_edit_rename_and_list(self):
        self.channels.extend([FUTURE, FUTURE_CHANNEL])
        self.assertIn(FUTURE_CHANNEL['id'], [c['id'] for c in self.action.list_channels()])
        self.assertEqual(self.action.create_channel('sound-notes', FUTURE['id'])['category_id'], FUTURE['id'])
        self.assertEqual(self.action.send_message(FUTURE_CHANNEL['id'], 'hello')['status'], 'sent')
        self.assertEqual(self.action.edit_message(FUTURE_CHANNEL['id'], '999999999999999999', 'edited')['status'], 'edited')
        self.assertEqual(self.action.rename_channel(FUTURE_CHANNEL['id'], 'sound-planning')['status'], 'renamed')

    def test_protected_child_remains_denied_after_move_and_rename(self):
        self.channels = [TEAM, ADMIN, FUTURE, NORMAL,
                         dict(BLOCKED, parent_id=FUTURE['id'], name='ordinary-notes')]
        for operation in (lambda: self.action.send_message(BLOCKED['id'], 'bad'),
                          lambda: self.action.rename_channel(BLOCKED['id'], 'safe'),
                          lambda: self.action.edit_message(BLOCKED['id'], '999999999999999999', 'bad')):
            with self.assertRaises(PermissionError):
                operation()
        self.assertEqual(self.writes(), [])

    def test_private_future_category_cannot_be_read_or_created_in(self):
        self.channels.extend([dict(FUTURE, name='Staff Only'), FUTURE_CHANNEL])
        self.assertNotIn(FUTURE_CHANNEL['id'], [c['id'] for c in self.action.list_channels()])
        with self.assertRaises(PermissionError):
            self.action.create_channel('safe', FUTURE['id'])
        self.assertEqual(self.writes(), [])

    def test_blocked_operations_never_write(self):
        for call in (lambda: self.action.send_message(BLOCKED['id'], 'bad'),
                     lambda: self.action.create_channel('safe', ADMIN['id']),
                     lambda: self.action.rename_channel(BLOCKED['id'], 'safe'),
                     lambda: self.action.edit_message(BLOCKED['id'], '999999999999999999', 'bad')):
            with self.assertRaises(PermissionError): call()
        self.assertEqual(self.writes(), [])

    def test_move_between_resolution_and_write_is_denied(self):
        original = self.action.refresh
        count = 0
        def changing_refresh():
            nonlocal count
            count += 1
            if count == 2:
                self.channels = [TEAM, ADMIN, dict(NORMAL, parent_id=ADMIN['id']), BLOCKED]
            original()
        self.action.refresh = changing_refresh
        with self.assertRaises(PermissionError):
            self.action.send_message(NORMAL['id'], 'bad')
        self.assertEqual(self.writes(), [])

    def test_missing_discord_permission_propagates(self):
        original = self.action._call
        def forbidden(method, path, **kwargs):
            if method == 'POST': raise actions.httpx.HTTPError('403 Forbidden')
            return original(method, path, **kwargs)
        self.action._call = forbidden
        with self.assertRaises(actions.httpx.HTTPError):
            self.action.send_message(NORMAL['id'], 'hello')

    def test_cannot_edit_someone_elses_message(self):
        original = self.action._call
        def authored_by_other(method, path, **kwargs):
            if method == 'GET' and '/messages/' in path:
                return {'id': '999999999999999999', 'author': {'id': DEV['id']}}
            return original(method, path, **kwargs)
        self.action._call = authored_by_other
        with self.assertRaises(PermissionError):
            self.action.edit_message(NORMAL['id'], '999999999999999999', 'bad')
        self.assertEqual(self.writes(), [])

    def test_ambiguity_and_deletion_privilege_surface(self):
        self.channels = [TEAM, ADMIN, NORMAL, dict(NORMAL, id='999999999999999999'), BLOCKED]
        with self.assertRaises(ValueError):
            self.action.send_message('general', 'hello')
        for name in ('delete_channel', 'delete_message', 'delete_role', 'edit_roles',
                     'set_permissions', 'create_webhook', 'create_invite', 'move_channel'):
            self.assertFalse(hasattr(actions.DiscordActions, name))
        self.assertEqual(self.writes(), [])

    def test_api_helper_denies_deletes_and_privilege_changes(self):
        raw = actions.DiscordActions()
        for method, path, payload in (
            ('DELETE', f'/channels/{NORMAL["id"]}', {}),
            ('DELETE', f'/channels/{NORMAL["id"]}/messages/999999999999999999', {}),
            ('POST', f'/guilds/{GID}/roles', {'name': 'admin', 'permissions': '8'}),
            ('PATCH', f'/channels/{NORMAL["id"]}', {'permission_overwrites': []}),
            ('POST', f'/channels/{NORMAL["id"]}/webhooks', {}),
            ('POST', f'/channels/{NORMAL["id"]}/invites', {}),
            ('PATCH', f'/guilds/{GID}', {'name': 'renamed'}),
        ):
            with self.subTest(method=method, path=path):
                with self.assertRaises(PermissionError):
                    raw._call(method, path, json=payload)

    def test_approval_notice_uses_stable_id(self):
        with patch.object(actions.DiscordActions, 'send_message', return_value={'status': 'sent'}) as send:
            self.assertEqual(actions.notify_proposal(12, 'jira_create'), 'posted_to_discord')
            self.assertEqual(send.call_args.args[0], NORMAL['id'])
        actions.CFG.approval_channel_id = 0
        self.assertEqual(actions.notify_proposal(13, 'jira_create'),
                         'not_posted: approval_channel_id_not_configured')

if __name__ == '__main__':
    unittest.main()
