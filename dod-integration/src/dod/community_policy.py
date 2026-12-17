"""Authorization for community commands, log destinations and event sources."""
import discord

from .history_policy import ADMINISTRATOR, ORDINARY_ROLE_NAMES, category_name, member_permissions, sensitive_name


def protected(channel, cfg):
    return (channel.id in cfg.blocked_channel_ids or channel.id in cfg.blocked_category_ids
            or getattr(channel, 'category_id', None) in cfg.blocked_category_ids
            or sensitive_name(channel.name))


def private_log_scope(channel, guild, bot_id, moderator_id):
    """Verify explicit overwrites, including role grants and member-specific exceptions."""
    if channel.guild.id != guild.id or channel.overwrites_for(guild.default_role).view_channel is not False:
        return False
    for subject, overwrite in channel.overwrites.items():
        if isinstance(subject, discord.Role) and moderator_id and subject.id == moderator_id:
            if overwrite.view_channel is True and not trusted_moderator_role(subject):
                return False
            continue
        if not isinstance(subject, discord.Role) and subject.id == bot_id:
            continue
        if any(getattr(overwrite, flag) is True for flag in
               ('view_channel', 'manage_channels', 'manage_roles', 'manage_webhooks')):
            return False
    return True


def trusted_moderator_role(role):
    if role is None or role.is_default():
        return False
    perms = role.permissions
    return perms.administrator or perms.moderate_members or perms.kick_members or perms.ban_members or perms.move_members


def public_source(channel, cfg, bot_id):
    """Limit copying to ordinary team channels. Reject threads and unverified parents."""
    if (channel is None or not isinstance(channel, (discord.TextChannel, discord.VoiceChannel,
                                                     discord.StageChannel, discord.CategoryChannel))
            or channel.guild.id != cfg.discord_guild or protected(channel, cfg)
            or not cfg.blocked_category_ids):
        return False
    guild = channel.guild
    parent_id = getattr(channel, 'category_id', None)
    parent = guild.get_channel(parent_id) if parent_id else None
    if parent_id and (not isinstance(parent, discord.CategoryChannel) or protected(parent, cfg)):
        return False
    if any(category_name(category.name).startswith('ADMINISTRATION') and
           category.id not in cfg.blocked_category_ids for category in guild.categories):
        return False
    if any(getattr(child, 'category_id', None) in cfg.blocked_category_ids and
           child.id not in cfg.blocked_channel_ids for child in guild.channels):
        return False
    scopes = [channel, parent] if parent else [channel]
    roles = [{'id': role.id, 'permissions': role.permissions.value} for role in guild.roles]
    ordinary = [role.id for role in guild.roles if role.name.casefold() in ORDINARY_ROLE_NAMES
                and not role.permissions.administrator]
    if not ordinary:
        return False
    grants = []
    for scope in scopes:
        entries = []
        for subject, permissions in scope.overwrites.items():
            if not isinstance(subject, discord.Role):
                if subject.id != bot_id:
                    return False
                continue
            allow, deny = permissions.pair()
            entries.append({'id': subject.id, 'type': 0, 'allow': allow.value, 'deny': deny.value})
        grants.append(entries)
    flags = discord.Permissions(view_channel=True, read_message_history=True)
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        flags = discord.Permissions(view_channel=True, connect=True)
    for role_id in ordinary:
        access = [member_permissions(guild.id, roles, {role_id}, scope) for scope in grants]
        if all(not value & ADMINISTRATOR and value & flags.value == flags.value for value in access):
            return True
    return False


def moderation_allowed(guild, actor, target, bot, permission, *, warning=False):
    if any(member.guild.id != guild.id for member in (actor, target, bot)):
        return False
    if target.id in (guild.owner_id, actor.id, bot.id) or target.guild_permissions.administrator:
        return False
    if bot.guild_permissions.administrator:
        return False
    if actor.is_timed_out() or not getattr(actor.guild_permissions, permission):
        return False
    if not warning and not getattr(bot.guild_permissions, permission):
        return False
    return (actor.id == guild.owner_id or actor.top_role > target.top_role) and bot.top_role > target.top_role


def known_voice_actor(entries, action, member_id, destination_id, happened, *, changed=None):
    """Discord often omits the target for moves. Never infer it from time or count."""
    matches = []
    for entry in entries:
        if (entry.action != action or getattr(entry.target, 'id', None) != member_id
                or abs((entry.created_at - happened).total_seconds()) > 6):
            continue
        if action in (discord.AuditLogAction.member_move, discord.AuditLogAction.member_disconnect):
            if getattr(entry.extra, 'count', None) != 1:
                continue
        if action == discord.AuditLogAction.member_move:
            if getattr(getattr(entry.extra, 'channel', None), 'id', None) != destination_id:
                continue
        if changed and any(getattr(entry.after, name, None) != value for name, value in changed.items()):
            continue
        matches.append(entry)
    return matches[0] if len(matches) == 1 and matches[0].user_id else None
