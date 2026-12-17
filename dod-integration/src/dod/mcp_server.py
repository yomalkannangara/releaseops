"""OAuth-protected remote MCP tools. All writes only STAGE; approval is in Discord."""
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote
import httpx
from fastmcp import FastMCP
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.server.dependencies import get_access_token
from .config import CFG
from .atlassian import Atlassian
from .queue import enqueue, get, pending
from .operations import validate_action
from .ollama import summarize
from .history_policy import HistoryPolicy, resolve_channel_reference
from .discord_actions import DiscordActions, notify_proposal
from .rich_content import template_outline

if not (CFG.public_base_url.startswith('https://') and CFG.github_client_id and
        CFG.github_client_secret and CFG.github_allowlist):
    raise SystemExit('MCP is disabled until PUBLIC_BASE_URL (HTTPS), GitHub OAuth ID/secret, and MCP_ALLOWED_GITHUB_USERS are configured.')

auth = GitHubProvider(client_id=CFG.github_client_id,client_secret=CFG.github_client_secret,base_url=CFG.public_base_url)
mcp=FastMCP('Delivery or Die — Discord Read + Jira/Confluence Proposals',auth=auth)


def authorized()->str:
    tok=get_access_token()
    claims=getattr(tok,'claims',{}) if tok else {}
    login=str(claims.get('login') or '').strip().lower()
    if not login or login not in CFG.github_allowlist:
        raise PermissionError('Your GitHub account is not authorized for the DOD MCP integration')
    return login


class Extract(HTMLParser):
    def __init__(self):super().__init__();self.parts=[]
    def handle_data(self, data):self.parts.append(data)


@mcp.tool()
def project_links()->dict:
    """Return Delivery or Die documentation and Jira workspace links (read-only)."""
    authorized()
    site=CFG.atlassian_site
    return {'jira':site+'/jira/software/projects/KAN/board', 'confluence':site+'/wiki/spaces/DOD',
            'approved_gcd':site+'/wiki/spaces/DOD/pages/229540', 'working_gdd':site+'/wiki/spaces/DOD/pages/'+CFG.gdd_page_id,
            'decision_database':site+'/wiki/spaces/DOD/database/327731'}


@mcp.tool()
def jira_issue(issue_key:str)->dict:
    """Read one Jira issue in KAN, status and summary only. Does not change it."""
    authorized()
    return Atlassian().jira_issue(issue_key.upper().strip())


@mcp.tool()
def jira_recent(limit:int=12)->list[dict]:
    """List recently updated KAN issues (read only)."""
    authorized()
    return Atlassian().search_issues('',max(1,min(limit,20)))


@mcp.tool()
def confluence_page(page_id:str)->dict:
    """Read an existing DOD Confluence classic page by numeric page ID (read only)."""
    authorized()
    page=Atlassian().get_page(page_id)
    parser=Extract()
    parser.feed((page.get('body',{}).get('storage') or {}).get('value',''))
    return {'id':page['id'],'title':page['title'],'version':page['version']['number'],
            'text':unescape(' '.join(parser.parts))[:12000]}


@mcp.tool()
def discord_history(channel_id:str,limit:int=20)->list[dict]:
    """Read recent messages in a permitted public DOD team channel (read-only).

    channel_id accepts a numeric Discord ID, #gameplay-design, or GAME DESIGN/gameplay-design.
    Resolve names in the configured server; reject ambiguous names. Never fetch
    messages unless the existing category, role and privacy policy authorizes.
    """
    authorized()
    if not CFG.history_enabled:
        raise PermissionError('Channel history is disabled in .env')
    if not CFG.discord_token:
        raise RuntimeError('Discord bot token missing')
    if CFG.history_mode not in ('allowlist', 'all_except'):
        raise PermissionError('Invalid DISCORD_HISTORY_MODE: denied')
    if not CFG.blocked_category_ids:
        raise PermissionError('Set DISCORD_BLOCKED_CATEGORY_IDS before reading Discord history')
    policy = HistoryPolicy(CFG.history_mode, CFG.allowed_channel_ids,
                           CFG.blocked_channel_ids, CFG.blocked_category_ids,
                           CFG.discord_guild)
    base = 'https://discord.com/api/v10'
    with httpx.Client(timeout=15) as client:
        head = {'Authorization': 'Bot ' + CFG.discord_token}
        bot_info = client.get(f'{base}/users/@me', headers=head)
        bot_info.raise_for_status()
        guild_channels = client.get(f'{base}/guilds/{CFG.discord_guild}/channels', headers=head)
        guild_channels.raise_for_status()
        guild_roles = client.get(f'{base}/guilds/{CFG.discord_guild}/roles', headers=head)
        guild_roles.raise_for_status()
        channels = guild_channels.json()
        channel = resolve_channel_reference(channel_id, channels, CFG.discord_guild)
        policy.authorize(channel, channels, guild_roles.json(),
                         bot_user_id=str(bot_info.json().get('id','')))
        resolved_id = str(channel['id'])
        res = client.get(f'{base}/channels/{resolved_id}/messages', headers=head,
                         params={'limit': max(1, min(limit, 50))})
        res.raise_for_status()
        messages = [m for m in res.json() if not m.get('author',{}).get('bot')]
        # Keep the output deliberately bounded: no attachment URLs or content
        # from unrelated embeds. Include a diagnosis if Discord masks all text.
        output = [{'id':m['id'], 'channel':channel.get('name',''),
                   'author':m.get('author',{}).get('username','unknown'),
                   'created':m.get('timestamp',''),
                   'content':(m.get('content') or '')[:2000],
                   'attachment_count':len(m.get('attachments') or []),
                   'embed_count':len(m.get('embeds') or [])}
                  for m in messages]
        if output and all(not m['content'] for m in output):
            for m in output:
                m['note'] = ('Message text unavailable. Check Message Content Intent '
                             'in the Discord Developer Portal; it may also be an '
                             'attachment-only or embed-only message.')
        return output


@mcp.tool()
def list_discord_channels()->list[dict]:
    """List public team text channels across permitted categories; hide protected channels."""
    authorized()
    return DiscordActions().list_channels()


@mcp.tool()
def create_discord_channel(name:str,category:str,topic:str='')->dict:
    """Create a public text channel in a permitted DOD category. No deletes."""
    authorized()
    return DiscordActions().create_channel(name,category,topic)


@mcp.tool()
def send_discord_message(channel:str,content:str)->dict:
    """Post to an authorized team text channel. Protected Administration channels denied."""
    authorized()
    return DiscordActions().send_message(channel,content)


@mcp.tool()
def edit_discord_message(channel:str,message_id:str,content:str)->dict:
    """Edit only a message previously authored by this bot in a permitted channel."""
    authorized()
    return DiscordActions().edit_message(channel,message_id,content)


@mcp.tool()
def preview_discord_card(channel:str,post_key:str,title:str,description:str,
                         sections:list[dict]|None=None,links:list[dict]|None=None,
                         thumbnail_url:str='',image_url:str='',image_description:str='',
                         revision:str='',image_base64:str='',image_filename:str='')->dict:
    """Dry-run a structured embed series in a permitted public DOD channel. No post is sent."""
    authorized()
    return DiscordActions().rich_post(channel,post_key,title,description,sections,links,
        thumbnail_url,image_url,image_description,revision,image_base64,image_filename,dry_run=True)


@mcp.tool()
def discord_card_template(channel:str)->dict:
    """Read the card outline for one authorized public DOD channel; no message is posted."""
    authorized()
    with DiscordActions() as actions:
        actions.refresh()
        target=actions.channel(channel)
        return {'channel_id':str(target['id']), 'channel_name':target['name'],
                **template_outline(target['name'])}


@mcp.tool()
def publish_discord_card(channel:str,post_key:str,title:str,description:str,
                         sections:list[dict]|None=None,links:list[dict]|None=None,
                         thumbnail_url:str='',image_url:str='',image_description:str='',
                         revision:str='',image_base64:str='',image_filename:str='')->dict:
    """Publish/update a versioned bot-owned card in a permitted public DOD channel. Discord-only; no Atlassian write."""
    authorized()
    return DiscordActions().rich_post(channel,post_key,title,description,sections,links,
        thumbnail_url,image_url,image_description,revision,image_base64,image_filename,dry_run=False)


@mcp.tool()
def rename_discord_channel(channel:str,new_name:str)->dict:
    """Rename an authorized public text channel (never Administration/private channels)."""
    authorized()
    return DiscordActions().rename_channel(channel,new_name)


@mcp.tool()
def local_meeting_summary(notes:str)->str:
    """Summarize Sinhala/English meeting notes using optional local Ollama; never changes data."""
    authorized()
    return summarize(notes)


def _propose(action,payload):
    actor=authorized()
    validate_action(action,payload)
    ident=enqueue(action,payload,'mcp:github:'+actor)
    notice=notify_proposal(ident, action)
    return {'proposal_id':ident,'status':'pending_discord_approval','discord_notification':notice,
            'message':f'No Jira/Confluence data changed. Server owner or authorized reviewer must inspect /review id:{ident}, acknowledge the exact payload, then /approve id:{ident} in Discord.'}


@mcp.tool()
def propose_jira_task(summary:str,description:str,parent_key:str='')->dict:
    """STAGE new Jira task in project KAN. Requires separate Discord approval before creation."""
    return _propose('jira_create',{'summary':summary,'description':description,'parent_key':parent_key})


@mcp.tool()
def propose_jira_update(issue_key:str,description:str)->dict:
    """STAGE a replacement Jira issue description; needs separate Discord approval."""
    return _propose('jira_update',{'issue_key':issue_key.upper().strip(),'description':description})


@mcp.tool()
def propose_jira_status(issue_key:str,status:str)->dict:
    """STAGE a Jira workflow transition (not automatic). Needs Discord approval."""
    return _propose('jira_transition',{'issue_key':issue_key.upper().strip(),'status':status})


@mcp.tool()
def propose_jira_comment(issue_key:str,comment:str)->dict:
    """STAGE a comment on a Jira KAN issue. Requires Discord approval."""
    return _propose('jira_comment',{'issue_key':issue_key.upper().strip(),'comment':comment})


@mcp.tool()
def propose_meeting_page(title:str,notes:str)->dict:
    """STAGE Confluence meeting minutes page under DOD Meetings. Requires Discord approval."""
    return _propose('confluence_meeting',{'title':title,'notes':notes})


@mcp.tool()
def propose_decision_page(title:str,notes:str)->dict:
    """STAGE a decision page under DOD Decision Register category, not a DB row. Requires Discord approval."""
    return _propose('confluence_decision',{'title':title,'notes':notes})


@mcp.tool()
def propose_confluence_append(page_id:str,text:str)->dict:
    """STAGE append to existing DOD classic page; approved GCD cannot be modified. Requires Discord approval."""
    return _propose('confluence_append',{'page_id':page_id,'text':text})


@mcp.tool()
def my_pending_proposals(limit:int=15)->list[dict]:
    """List pending proposals and IDs, without executing anything."""
    authorized()
    return [{'id':x['id'],'action':x['action'],'submitted_by':x['submitted_by']} for x in pending(limit)]


@mcp.tool()
def proposal_status(proposal_id:int)->dict:
    """Get current status of an approval proposal, no execution."""
    authorized()
    row=get(proposal_id)
    return {k:row[k] for k in ('id','action','submitted_by','status','result')} if row else {'error':'not found'}


def main():
    # Bind loopback only; a reverse TLS tunnel makes this remotely available to ChatGPT.
    mcp.run(transport='http',host='127.0.0.1',port=CFG.mcp_port)

if __name__=='__main__':main()
