"""DOD Discord history authorization: ordinary public team scope.

Do not infer trust from the bot's ability to access a channel. The bot can be
privileged. Every read must be checked against the guild, the category and
ordinary teammate channel visibility. New categories must pass the same checks.
"""
import re
import unicodedata
from dataclasses import dataclass

VIEW_CHANNEL = 1 << 10
READ_MESSAGE_HISTORY = 1 << 16
ADMINISTRATOR = 1 << 3

ORDINARY_ROLE_NAMES = frozenset({'developer', 'game designer', 'artist', 'playtester'})
# Defence in depth in case someone renames/moves an existing management channel.
PRIVATE_WORDS = ('management', 'private', 'confidential', 'secret', 'finance',
                 'budget', 'expenses', 'payroll', 'password', 'credential',
                 'security', 'leadership', 'staff-only', 'admin')


def category_name(name: str) -> str:
    normalized = unicodedata.normalize('NFKC', name or '').upper()
    return re.sub(r'^\s*\d+[^\w]*', '', normalized).strip()


def sensitive_name(name: str) -> bool:
    name = unicodedata.normalize('NFKC', name or '').casefold()
    compact = re.sub(r'[\W_]+', '', name)
    return (any(term in name for term in PRIVATE_WORDS) or 'staffonly' in compact or
            bool(re.search(r'(?<![a-z])hr(?![a-z])', name)))


def member_permissions(guild_id: int, guild_roles: list[dict],
                       member_role_ids: set[int], overwrites: list[dict]) -> int:
    """Discord guild role union followed by overwrite order.

    @everyone -> combined role overwrites -> member overwrites. We use a
    synthetic ordinary team member (no privileged roles), with no user-level
    overwrites. Unknown role IDs are not treated as grants.
    """
    everyone = next((r for r in guild_roles if int(r['id']) == guild_id), None)
    if not everyone:
        return 0
    permissions = int(everyone.get('permissions', 0))
    if permissions & ADMINISTRATOR:
        return 0  # Administrator visibility is not evidence of public access.
    for role in guild_roles:
        if int(role['id']) in member_role_ids:
            permissions |= int(role.get('permissions', 0))
    if permissions & ADMINISTRATOR:
        return permissions

    everyone_id = str(guild_id)
    ow = next((x for x in overwrites if str(x.get('id')) == everyone_id and x.get('type') == 0), None)
    if ow:
        permissions = (permissions & ~int(ow.get('deny', 0))) | int(ow.get('allow', 0))
    allow = deny = 0
    for item in overwrites:
        if item.get('type') == 0 and int(item.get('id', 0)) in member_role_ids:
            allow |= int(item.get('allow', 0))
            deny |= int(item.get('deny', 0))
    return (permissions & ~deny) | allow


@dataclass(frozen=True)
class HistoryPolicy:
    mode: str
    allowed_channel_ids: frozenset[int]
    blocked_channel_ids: frozenset[int]
    blocked_category_ids: frozenset[int]
    guild_id: int

    def validate_protected_children(self, categories: list[dict]) -> None:
        # Remember protected children by ID in configuration. If a moderator
        # later moves one into a team category, its ID must remain denied.
        for item in categories:
            if (item.get('type') == 4 and
                    category_name(item.get('name', '')).startswith('ADMINISTRATION')):
                try:
                    category_id = int(item['id'])
                except (KeyError, ValueError, TypeError):
                    raise PermissionError('Cannot verify Administrations category ID') from None
                if category_id not in self.blocked_category_ids:
                    raise PermissionError('Add Administrations ID to DISCORD_BLOCKED_CATEGORY_IDS')
            if str(item.get('parent_id', '')).isdecimal() and \
                    int(item['parent_id']) in self.blocked_category_ids:
                try:
                    child_id = int(item['id'])
                except (KeyError, ValueError, TypeError):
                    raise PermissionError('Cannot verify protected child IDs') from None
                if child_id not in self.blocked_channel_ids:
                    raise PermissionError('Add all protected child IDs to DISCORD_BLOCKED_CHANNEL_IDS')

    def authorize(self, channel: dict, categories: list[dict], roles: list[dict],
                  bot_user_id: str = '') -> None:
        self.validate_protected_children(categories)
        try:
            channel_id = int(channel['id'])
        except (KeyError, ValueError, TypeError):
            raise PermissionError('Invalid channel ID') from None
        if str(channel.get('guild_id', '')) != str(self.guild_id):
            raise PermissionError('Channel is outside the configured DOD server')
        if channel.get('type') != 0:
            raise PermissionError('Only ordinary text channels are supported')
        if channel_id in self.blocked_channel_ids:
            raise PermissionError('Channel is explicitly blocked')
        parent_id = channel.get('parent_id')
        if not parent_id:
            raise PermissionError('Uncategorized channels are excluded')
        try:
            category_id = int(parent_id)
        except (ValueError, TypeError):
            raise PermissionError('Invalid category ID') from None
        if category_id in self.blocked_category_ids:
            raise PermissionError('Category is explicitly blocked')
        category = next((c for c in categories if c.get('type') == 4
                         and str(c.get('id')) == str(category_id)
                         and str(c.get('guild_id')) == str(self.guild_id)), None)
        if not category:
            raise PermissionError('Parent category could not be verified')
        if sensitive_name(category.get('name', '')) or sensitive_name(channel.get('name', '')):
            raise PermissionError('Private/management channel denied')
        if self.mode == 'allowlist':
            if channel_id not in self.allowed_channel_ids:
                raise PermissionError('Channel is not on DISCORD_ALLOWED_CHANNEL_IDS')
        elif self.mode == 'all_except':
            pass  # All categories remain subject to ID, name and visibility checks.
        else:
            raise PermissionError('Unknown DISCORD_HISTORY_MODE; denied')

        # A specially restricted channel inside any category is still private.
        # Ensure a representative ordinary team role could read the messages.
        # This does not confer bot access; Discord independently enforces that.
        team_ids = [int(r['id']) for r in roles
                    if str(r.get('name', '')).casefold() in ORDINARY_ROLE_NAMES
                    and not (int(r.get('permissions', 0)) & ADMINISTRATOR)]
        if not team_ids:
            raise PermissionError('Ordinary team roles not found: fail closed')
        channel_overwrites = channel.get('permission_overwrites', [])
        category_overwrites = category.get('permission_overwrites', [])
        if not isinstance(channel_overwrites, list) or not isinstance(category_overwrites, list):
            raise PermissionError('Cannot verify channel permissions')
        # Additional user-specific overwrites usually signal a tailored/private
        # channel. Ignore only the setup bot's own member overwrite, which is
        # present on the original DOD channels by design. Fail closed for others.
        for ow in channel_overwrites + category_overwrites:
            if ow.get('type') == 1 and str(ow.get('id')) != str(bot_user_id):
                raise PermissionError('Tailored member permissions: channel is private')
        required = VIEW_CHANNEL | READ_MESSAGE_HISTORY
        # Both channel and category guards must allow at least one ordinary role.
        # Discord copies category permissions to synced channels, but we check both
        # to prevent channel-specific bypasses of protected categories.
        for role_id in team_ids:
            if (member_permissions(self.guild_id, roles, {role_id}, category_overwrites) & required) != required:
                continue
            if (member_permissions(self.guild_id, roles, {role_id}, channel_overwrites) & required) == required:
                return
        raise PermissionError('Channel is not readable by ordinary DOD team roles')


def authorize_category_for_creation(policy: HistoryPolicy, category: dict,
                                    roles: list[dict], bot_user_id: str = '') -> None:
    """Create only in an existing ordinary, publicly visible team category."""
    if str(category.get('guild_id', '')) != str(policy.guild_id) or category.get('type') != 4:
        raise PermissionError('Invalid category for configured Discord server')
    try:
        category_id = int(category['id'])
    except (KeyError, ValueError, TypeError):
        raise PermissionError('Invalid category ID') from None
    if category_id in policy.blocked_category_ids or sensitive_name(category.get('name', '')):
        raise PermissionError('Protected administration/private category')
    if policy.mode != 'all_except':
        raise PermissionError('Channel creation requires DISCORD_HISTORY_MODE=all_except')
    ow = category.get('permission_overwrites', [])
    if not isinstance(ow, list):
        raise PermissionError('Cannot verify category overwrites')
    if any(x.get('type') == 1 and str(x.get('id')) != str(bot_user_id) for x in ow):
        raise PermissionError('Tailored private-category permissions are blocked')
    team_ids = [int(r['id']) for r in roles
                if str(r.get('name', '')).casefold() in ORDINARY_ROLE_NAMES
                and not (int(r.get('permissions', 0)) & ADMINISTRATOR)]
    required = VIEW_CHANNEL | READ_MESSAGE_HISTORY
    if not team_ids or not any((member_permissions(policy.guild_id, roles, {role_id}, ow) & required) == required
                               for role_id in team_ids):
        raise PermissionError('Category not readable by ordinary DOD team roles')


def resolve_category_reference(reference: str, channels: list[dict], guild_id: int) -> dict:
    raw = (reference or '').strip()
    categories = [c for c in channels if c.get('type') == 4 and str(c.get('guild_id')) == str(guild_id)]
    if not raw:
        raise ValueError('Supply a category name or ID')
    matches = [c for c in categories if str(c['id']) == raw] if raw.isdecimal() else [
        c for c in categories if category_name(c.get('name', '')).casefold() == category_name(raw).casefold()]
    if len(matches) != 1:
        raise ValueError('Category not found or ambiguous; use numeric category ID')
    return matches[0]


def resolve_channel_reference(reference: str, channels: list[dict], guild_id: int) -> dict:
    """Resolve a channel ID, #name or category/name within one configured server.

    Never choose an arbitrary match; duplicate names require an ID or category/name.
    Authorization is a separate mandatory check after resolution.
    """
    raw = (reference or '').strip()
    if not raw:
        raise ValueError('Provide a channel ID, #channel-name, or category/channel-name')
    # Accept <#123> mentions as well as bare numeric Discord snowflakes.
    mention = re.fullmatch(r'<#(\d+)>', raw)
    if mention:
        raw = mention.group(1)
    if raw.isdecimal():
        matches = [c for c in channels if str(c.get('id')) == raw and
                   str(c.get('guild_id')) == str(guild_id) and c.get('type') == 0]
        if len(matches) != 1:
            raise ValueError('Channel ID not found in the configured Discord server')
        return matches[0]
    raw = raw.lstrip('#').strip()
    if '/' in raw:
        category, name = [x.strip().lstrip('#').casefold() for x in raw.split('/', 1)]
        matches = [c for c in channels if c.get('type') == 0 and
                   str(c.get('guild_id')) == str(guild_id) and
                   str(c.get('name','')).casefold() == name and
                   any(parent.get('type') == 4 and
                       str(parent.get('id')) == str(c.get('parent_id')) and
                       str(parent.get('guild_id')) == str(guild_id) and
                       category_name(parent.get('name','')).casefold() == category
                       for parent in channels)]
    else:
        matches = [c for c in channels if c.get('type') == 0 and
                   str(c.get('guild_id')) == str(guild_id) and
                   str(c.get('name','')).casefold() == raw.casefold()]
    if len(matches) != 1:
        raise ValueError('Channel name not found or ambiguous. Use category/channel-name or numeric ID.')
    return matches[0]
