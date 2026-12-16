"""Run with python -m dod.discord_bot. Slash commands; no self-bot or DMs."""
import asyncio
import json
import logging
import discord
from discord import app_commands
from discord.ext import commands
from .config import CFG
from .queue import enqueue, pending, get, claim, finish, reject
from .operations import validate_action, execute
from .atlassian import Atlassian
from .ollama import summarize
from .discord_actions import notify_proposal

logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')

if not CFG.discord_token or not CFG.discord_guild:
    raise SystemExit('Set DISCORD_BOT_TOKEN and DISCORD_GUILD_ID in .env')

intents = discord.Intents.default()
intents.message_content = CFG.history_enabled
bot = commands.Bot(command_prefix=commands.when_mentioned, intents=intents, help_command=None)
_synced = False


def team_ok(ctx: discord.Interaction) -> bool:
    return bool(ctx.guild_id == CFG.discord_guild and ctx.guild and (
        ctx.user.id == ctx.guild.owner_id or ctx.user.id in CFG.team_ids or ctx.user.id in CFG.approver_ids))


def approve_ok(ctx: discord.Interaction) -> bool:
    return bool(ctx.guild_id == CFG.discord_guild and ctx.guild and (
        ctx.user.id == ctx.guild.owner_id or ctx.user.id in CFG.approver_ids))


async def reply(inter: discord.Interaction, msg: str):
    # Ephemeral output ensures sensitive project content isn't broadcast by default.
    if inter.response.is_done():
        await inter.followup.send(msg[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    else:
        await inter.response.send_message(msg[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def stage(inter: discord.Interaction, action: str, payload: dict):
    if not team_ok(inter): return await reply(inter, 'Not authorized. Ask the server owner to add your user ID to TEAM_USER_IDS.')
    try:
        validate_action(action, payload)
        key=enqueue(action,payload,f'discord:{inter.user.id}')
    except Exception as exc:
        return await reply(inter,f'Proposal rejected: {str(exc)[:300]}')
    await inter.response.defer(ephemeral=True)
    notice=await asyncio.to_thread(notify_proposal, key, action)
    await reply(inter,f'Proposal **#{key}** staged ({action}). No Jira/Confluence changes yet. An authorized reviewer must run `/approve id:{key}` after `/review id:{key}`. Notification: {notice}.')


@bot.event
async def on_ready():
    global _synced
    if _synced:return
    guild=discord.Object(id=CFG.discord_guild)
    bot.tree.copy_global_to(guild=guild)
    try:
        synced=await bot.tree.sync(guild=guild)
        logging.info('Ready as %s; synced %d commands to guild %d',bot.user,len(synced),CFG.discord_guild)
        _synced=True
    except discord.HTTPException:
        logging.exception('Could not sync commands; check applications.commands scope and bot installation')


@bot.tree.command(name='dod_help',description='Show Delivery or Die bot commands and links')
async def dod_help(inter:discord.Interaction):
    if not team_ok(inter):return await reply(inter,'Not authorized. Contact the server owner.')
    await reply(inter,'''**Delivery or Die project tools**
`/task` create proposal, `/edit_task` replace description proposal, `/change_status` transition proposal, `/comment` propose Jira comment; `/decision` stage a Confluence decision page; `/meeting` open written meeting notes form; `/append` stage a Confluence page addition.
`/jira` view issue; `/progress` list latest KAN items; `/docs` show project links; `/summarize` optional local AI.
Reviewers: `/approvals`, `/review`, `/approve`, `/reject`.
**All modifications require `/approve`.**''')


@bot.tree.command(name='task',description='Propose a Jira Task in project KAN')
@app_commands.describe(title='Task title',details='Work description and acceptance criteria',parent='Optional epic KAN-2 etc')
async def task(inter:discord.Interaction,title:str,details:str,parent:str=''):
    await stage(inter,'jira_create',{'summary':title,'description':details,'parent_key':parent})


@bot.tree.command(name='comment',description='Propose a Jira comment')
async def comment(inter:discord.Interaction,issue:str,text:str):
    await stage(inter,'jira_comment',{'issue_key':issue.upper().strip(),'comment':text})


@bot.tree.command(name='edit_task',description='Propose replacement of a Jira issue description (requires review)')
async def edit_task(inter:discord.Interaction,issue:str,description:str):
    await stage(inter,'jira_update',{'issue_key':issue.upper().strip(),'description':description})


@bot.tree.command(name='change_status',description='Propose transition of a Jira issue status')
async def change_status(inter:discord.Interaction,issue:str,status:str):
    await stage(inter,'jira_transition',{'issue_key':issue.upper().strip(),'status':status})


@bot.tree.command(name='decision',description='Propose a decision entry in Confluence')
@app_commands.describe(title='Decision title',notes='Explicit decision, rationale, status and related Jira issue')
async def decision(inter:discord.Interaction,title:str,notes:str):
    await stage(inter,'confluence_decision',{'title':title,'notes':notes})


class MeetingModal(discord.ui.Modal,title='DOD written meeting notes'):
    meeting_title = discord.ui.TextInput(label='Meeting title',max_length=150,placeholder='Sprintless planning — 2026-12-16')
    notes = discord.ui.TextInput(label='What happened? Sinhala / English OK',style=discord.TextStyle.paragraph,max_length=4000,placeholder='Include agreements, owners, unresolved questions...')

    async def on_submit(self, inter:discord.Interaction):
        await stage(inter,'confluence_meeting',{'title':str(self.meeting_title),'notes':str(self.notes)})


@bot.tree.command(name='meeting',description='Write meeting notes for approval into Confluence')
async def meeting(inter:discord.Interaction):
    if not team_ok(inter):return await reply(inter,'Not authorized.')
    await inter.response.send_modal(MeetingModal())


@bot.tree.command(name='append',description='Propose adding a paragraph to an existing DOD Confluence page')
async def append(inter:discord.Interaction,page_id:str,text:str):
    await stage(inter,'confluence_append',{'page_id':page_id,'text':text})


@bot.tree.command(name='jira',description='Read Jira KAN issue status')
async def jira(inter:discord.Interaction,issue:str):
    if not team_ok(inter):return await reply(inter,'Not authorized.')
    await inter.response.defer(ephemeral=True)
    try:
        item=await asyncio.to_thread(Atlassian().jira_issue,issue.upper().strip())
        await reply(inter, f"**{item['key']}** {item['summary']} — {item['status']}\n{item['url']}")
    except Exception as exc:await reply(inter,f'Could not read Jira: {str(exc)[:200]}')


@bot.tree.command(name='progress',description='Read the most recently updated Jira KAN items')
async def progress(inter:discord.Interaction):
    if not team_ok(inter):return await reply(inter,'Not authorized.')
    await inter.response.defer(ephemeral=True)
    try:
        items=await asyncio.to_thread(Atlassian().search_issues,'',12)
        await reply(inter,'Latest Jira items (not a milestone completion calculation):\n'+'\n'.join(f"{x['key']} [{x['status']}] {x['summary'][:90]}" for x in items))
    except Exception as exc:await reply(inter,f'Could not read Jira: {str(exc)[:200]}')


@bot.tree.command(name='docs',description='Open Delivery or Die Atlassian workspace links')
async def docs(inter:discord.Interaction):
    if not team_ok(inter):return await reply(inter,'Not authorized.')
    site=CFG.atlassian_site
    await reply(inter,f'Jira: {site}/jira/software/projects/KAN/board\nWiki: {site}/wiki/spaces/DOD\nGCD: {site}/wiki/spaces/DOD/pages/229540\nGDD: {site}/wiki/spaces/DOD/pages/262430\nDecisions: {site}/wiki/spaces/DOD/database/327731')


@bot.tree.command(name='summarize',description='Summarize written notes with optional local Ollama (no writes)')
async def summarize_cmd(inter:discord.Interaction,notes:str):
    if not team_ok(inter):return await reply(inter,'Not authorized.')
    await inter.response.defer(ephemeral=True)
    try:
        out=await asyncio.to_thread(summarize,notes)
        await reply(inter,out)
    except Exception as exc:await reply(inter,f'Unable to summarize: {str(exc)[:200]}')


@bot.tree.command(name='approvals',description='List pending writes (reviewer only)')
async def approvals(inter:discord.Interaction):
    if not approve_ok(inter):return await reply(inter,'Only the server owner or APPROVER_USER_IDS can review writes.')
    rows=pending(15)
    await reply(inter,'**Pending approval**\n'+('\n'.join(f"#{x['id']} {x['action']} from {x['submitted_by']}" for x in rows) if rows else 'None.'))


@bot.tree.command(name='review',description='Read exact proposed write before approval (reviewer only)')
async def review(inter:discord.Interaction,id:int):
    if not approve_ok(inter):return await reply(inter,'Reviewer permission required.')
    row=get(id)
    if not row:return await reply(inter,'Not found')
    await reply(inter, f"Proposal #{id} status={row['status']} action={row['action']}\n```json\n{row['payload'][:1550]}\n```\nUse `/approve` to execute or `/reject` to discard.")


@bot.tree.command(name='approve',description='Execute one reviewed proposal against Jira/Confluence (reviewer only)')
async def approve(inter:discord.Interaction,id:int):
    if not approve_ok(inter):return await reply(inter,'Reviewer permission required.')
    row=get(id)
    if not row or row['status']!='pending':return await reply(inter,'Proposal not pending or already used.')
    # Require deliberate review in the UI; no silent auto-execution by tools.
    await inter.response.defer(ephemeral=True)
    claimed=claim(id,f'discord:{inter.user.id}')
    if not claimed:return await reply(inter,'Already processed by another reviewer.')
    try:
        output=await asyncio.to_thread(execute,claimed['action'],json.loads(claimed['payload']))
        finish(id,'approved',output)
        await reply(inter,f'Approved and executed **#{id}**: {output}')
    except Exception as exc:
        finish(id,'failed',str(exc))
        await reply(inter,f'**#{id}** failed: {str(exc)[:250]}. Review permissions/config. If action may have partially succeeded, check Atlassian before proposing again.')


@bot.tree.command(name='reject',description='Reject one pending proposal (reviewer only)')
async def reject_cmd(inter:discord.Interaction,id:int):
    if not approve_ok(inter):return await reply(inter,'Reviewer permission required.')
    ok=reject(id,f'discord:{inter.user.id}')
    await reply(inter,f'Proposal #{id} '+('rejected.' if ok else 'not pending / already processed.'))


def main():
    bot.run(CFG.discord_token,log_handler=None)


if __name__=='__main__':main()
