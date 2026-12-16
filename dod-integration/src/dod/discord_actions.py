"""Discord API actions: no deletes, no permission edits, no protected categories.

All Discord operations run via the bot token inside the configured guild.
All channel reads/writes require the same team-visibility privacy policy.
"""
import re
import httpx
from .config import CFG
from .history_policy import (HistoryPolicy, resolve_channel_reference,
    resolve_category_reference, authorize_category_for_creation, sensitive_name)

BASE = 'https://discord.com/api/v10'
CHANNEL_NAME = re.compile(r'^[a-z0-9][a-z0-9_-]{0,99}$')
SNOWFLAKE = re.compile(r'^\d{15,22}$')


def validate_name(name: str) -> str:
    name = (name or '').strip().lower()
    if not CHANNEL_NAME.fullmatch(name) or sensitive_name(name):
        raise ValueError('Use a non-sensitive channel name with lowercase letters, digits, - or _ (1-100 chars)')
    return name


def validate_content(content: str) -> str:
    if not isinstance(content, str) or not content.strip() or len(content) > 2000:
        raise ValueError('Message must be 1-2000 characters')
    return content


class DiscordActions:
    def __init__(self):
        if not CFG.discord_actions_enabled:
            raise PermissionError('DISCORD_ACTIONS_ENABLED is false in .env')
        if not CFG.history_enabled or CFG.history_mode != 'all_except':
            raise PermissionError('Actions require ENABLE_CHANNEL_HISTORY=true and DISCORD_HISTORY_MODE=all_except')
        if not CFG.discord_token or not CFG.discord_guild:
            raise PermissionError('Discord bot or guild is not configured')
        if not CFG.blocked_category_ids:
            raise PermissionError('Set DISCORD_BLOCKED_CATEGORY_IDS before enabling Discord actions')
        self.client = httpx.Client(timeout=15)
        self.headers = {'Authorization': 'Bot ' + CFG.discord_token}
        self.policy = HistoryPolicy(CFG.history_mode, CFG.allowed_channel_ids,
                                    CFG.blocked_channel_ids, CFG.blocked_category_ids,
                                    CFG.discord_guild)
        self.bot_user_id = ''
        self.channels = []
        self.roles = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.client.close()

    def _call(self, method, path, **kwargs):
        guild = str(CFG.discord_guild)
        numeric = r'\d{15,22}'
        read_paths = {'/users/@me', f'/guilds/{guild}/channels', f'/guilds/{guild}/roles'}
        safe = (method == 'GET' and (path in read_paths or
                re.fullmatch(rf'/channels/{numeric}/messages/{numeric}', path)))
        safe = safe or (method == 'POST' and path == f'/guilds/{guild}/channels' and
                        set(kwargs.get('json', {})) == {'name', 'type', 'parent_id', 'topic', 'permission_overwrites'} and
                        kwargs['json'].get('type') == 0)
        safe = safe or (method == 'POST' and re.fullmatch(rf'/channels/{numeric}/messages', path) and
                        set(kwargs.get('json', {})) == {'content', 'allowed_mentions'} and
                        kwargs['json']['allowed_mentions'] == {'parse': []})
        safe = safe or (method == 'PATCH' and re.fullmatch(rf'/channels/{numeric}', path) and
                        set(kwargs.get('json', {})) == {'name'})
        safe = safe or (method == 'PATCH' and re.fullmatch(rf'/channels/{numeric}/messages/{numeric}', path) and
                        set(kwargs.get('json', {})) == {'content', 'allowed_mentions'} and
                        kwargs['json']['allowed_mentions'] == {'parse': []})
        if not safe:
            raise PermissionError('Discord API operation is not allowed')
        response = self.client.request(method, BASE + path, headers=self.headers, **kwargs)
        response.raise_for_status()
        return response.json() if response.content else {}

    def refresh(self):
        self.bot_user_id = str(self._call('GET', '/users/@me')['id'])
        self.channels = self._call('GET', f'/guilds/{CFG.discord_guild}/channels')
        self.policy.validate_protected_children(self.channels)
        self.roles = self._call('GET', f'/guilds/{CFG.discord_guild}/roles')

    def channel(self, reference):
        channel = resolve_channel_reference(reference, self.channels, CFG.discord_guild)
        self.policy.authorize(channel, self.channels, self.roles, self.bot_user_id)
        return channel

    def category(self, reference):
        cat = resolve_category_reference(reference, self.channels, CFG.discord_guild)
        authorize_category_for_creation(self.policy, cat, self.roles, self.bot_user_id)
        return cat

    def recheck_channel(self, channel_id):
        """Reload Discord state and authorize the stable ID just before an operation."""
        self.refresh()
        return self.channel(str(channel_id))

    def recheck_category(self, category_id):
        self.refresh()
        return self.category(str(category_id))

    def list_channels(self):
        with self:
            self.refresh()
            visible = []
            for c in self.channels:
                if c.get('type') != 0:
                    continue
                try:
                    self.policy.authorize(c, self.channels, self.roles, self.bot_user_id)
                except (PermissionError, ValueError, KeyError):
                    continue
                visible.append({'id':str(c['id']), 'name':c['name'], 'category_id':str(c['parent_id'])})
            return visible

    def create_channel(self, name: str, category: str, topic: str = ''):
        name = validate_name(name)
        if len(topic) > 1024:
            raise ValueError('Channel topic must be <= 1024 characters')
        with self:
            self.refresh()
            cat = self.category(category)
            if any(c.get('type') == 0 and c.get('parent_id') == cat['id'] and c.get('name') == name for c in self.channels):
                raise ValueError('Channel already exists in this category')
            cat = self.recheck_category(cat['id'])
            if any(c.get('type') == 0 and str(c.get('parent_id')) == str(cat['id']) and c.get('name') == name
                   for c in self.channels):
                raise ValueError('Channel already exists in this category')
            created = self._call('POST', f'/guilds/{CFG.discord_guild}/channels', json={
                'name':name, 'type':0, 'parent_id':cat['id'], 'topic':topic,
                # inherit category permissions, without granting any new roles
                'permission_overwrites':cat.get('permission_overwrites', [])
            })
            return {'id':str(created['id']), 'name':created['name'], 'category_id':str(cat['id'])}

    def send_message(self, channel: str, content: str):
        content = validate_content(content)
        with self:
            self.refresh()
            target = self.channel(channel)
            target = self.recheck_channel(target['id'])
            msg = self._call('POST', f"/channels/{target['id']}/messages", json={
                'content':content, 'allowed_mentions':{'parse':[]}
            })
            return {'message_id':str(msg['id']), 'channel_id':str(target['id']), 'status':'sent'}

    def edit_message(self, channel: str, message_id: str, content: str):
        content = validate_content(content)
        if not SNOWFLAKE.fullmatch(str(message_id)):
            raise ValueError('Invalid Discord message ID')
        with self:
            self.refresh()
            target = self.channel(channel)
            target = self.recheck_channel(target['id'])
            msg = self._call('GET', f"/channels/{target['id']}/messages/{message_id}")
            if str(msg.get('author', {}).get('id')) != self.bot_user_id:
                raise PermissionError('Only this bot’s own messages can be edited')
            target = self.recheck_channel(target['id'])
            edited = self._call('PATCH', f"/channels/{target['id']}/messages/{message_id}", json={
                'content':content, 'allowed_mentions':{'parse':[]}
            })
            return {'message_id':str(edited['id']), 'status':'edited'}

    def rename_channel(self, channel: str, new_name: str):
        new_name = validate_name(new_name)
        with self:
            self.refresh()
            target = self.channel(channel)
            target = self.recheck_channel(target['id'])
            if any(c.get('type') == 0 and str(c.get('parent_id')) == str(target['parent_id'])
                   and c.get('name') == new_name and str(c.get('id')) != str(target['id']) for c in self.channels):
                raise ValueError('Channel name already exists in this category')
            updated = self._call('PATCH', f"/channels/{target['id']}", json={'name':new_name})
            return {'channel_id':str(updated['id']), 'name':updated['name'], 'status':'renamed'}


def notify_proposal(proposal_id: int, action: str) -> str:
    """Best-effort, non-sensitive notification; staged Jira/Confluence writes still need /approve.

    Message cannot execute approvals. Never post in protected/private channels.
    """
    try:
        content = (f'📋 **DOD proposal #{int(proposal_id)}** ({action}) is awaiting review. '
                   f'An authorized reviewer can run `/review id:{int(proposal_id)}` then '
                   f'`/approve id:{int(proposal_id)}` or `/reject id:{int(proposal_id)}`. '
                   'No Jira/Confluence changes have been made.')
        channel_id = CFG.approval_channel_id
        if not SNOWFLAKE.fullmatch(str(channel_id)):
            return 'not_posted: approval_channel_id_not_configured'
        DiscordActions().send_message(str(channel_id), content)
        return 'posted_to_discord'
    except Exception as exc:
        # The proposal is durable even if Discord notification cannot be posted.
        # Avoid exposing credentials or full HTTP response in ChatGPT output.
        return 'not_posted: ' + type(exc).__name__
