"""Run with python -m dod.discord_bot. Slash commands; no self-bot or DMs."""
import asyncio
import json
import io
import logging
import discord
from discord import app_commands
from discord.ext import commands
from .config import CFG
from .queue import enqueue, pending, get, claim, finish, reject, mark_shown, confirm_review, payload_digest
from .operations import validate_action, execute
from .atlassian import Atlassian
from .ollama import summarize
from .discord_actions import notify_proposal
from .discord_ui import proposal_card, information_card

logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')

if not CFG.discord_token or not CFG.discord_guild:
    raise SystemExit('Set DISCORD_BOT_TOKEN and DISCORD_GUILD_ID in .env')

intents = discord.Intents.default()
intents.message_content = CFG.history_enabled
intents.members = CFG.community_enabled


class OracleBot(commands.Bot):
    async def setup_hook(self):
        if CFG.community_enabled:
            await self.load_extension('dod.community')


bot = OracleBot(command_prefix=commands.when_mentioned, intents=intents, help_command=None)
_synced = False


def team_ok(ctx: discord.Interaction) -> bool:
    return bool(ctx.guild_id == CFG.discord_guild and ctx.guild and (
        ctx.user.id == ctx.guild.owner_id or ctx.user.id in CFG.team_ids or ctx.user.id in CFG.approver_ids))


async def approve_ok(ctx: discord.Interaction) -> bool:
    """Fetch current guild membership on every reviewer action, including buttons."""
    if ctx.guild_id != CFG.discord_guild or not ctx.guild:
        return False
    try:
        member = await ctx.guild.fetch_member(ctx.user.id)
    except (discord.HTTPException, discord.Forbidden, discord.NotFound):
        return False
    if member.id != ctx.user.id:
        return False
    role_ids = {role.id for role in member.roles}
    return bool(member.id == ctx.guild.owner_id or member.id in CFG.approver_ids or
                role_ids.intersection(CFG.approver_role_ids))


async def reply_embed(inter: discord.Interaction, embed: discord.Embed, **kwargs):
    kwargs.update(ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    if inter.response.is_done():
        await inter.followup.send(embed=embed, **kwargs)
    else:
        await inter.response.send_message(embed=embed, **kwargs)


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
    await reply(inter,f'Proposal **#{key}** staged ({action}). No Jira/Confluence changes yet. An authorized reviewer must inspect `/review id:{key}`, acknowledge the exact payload, then run `/approve id:{key}`. Notification: {notice}.')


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
    await reply_embed(inter, information_card('Delivery or Die · Commands',
        'Project reads and proposals are available here. Jira and Confluence changes require a reviewer.', [
        ('Create proposals', '`/task` `/edit_task` `/change_status` `/comment` `/decision` `/meeting` `/append`'),
        ('Read project', '`/jira` `/progress` `/docs` `/summarize`'),
        ('Reviewers', '`/approvals` → `/review` → `/acknowledge` → `/approve` or `/reject`')]))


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
        await reply_embed(inter, information_card('Latest Jira items',
            'Recently updated KAN issues · not a milestone completion calculation',
            [(x['key'] + ' · ' + x['status'], x['summary']) for x in items]))
    except Exception as exc:await reply(inter,f'Could not read Jira: {str(exc)[:200]}')


@bot.tree.command(name='docs',description='Open Delivery or Die Atlassian workspace links')
async def docs(inter:discord.Interaction):
    if not team_ok(inter):return await reply(inter,'Not authorized.')
    site=CFG.atlassian_site
    await reply_embed(inter, information_card('Delivery or Die · Documents', 'Approved and working project references', [
        ('Jira', f'[KAN board]({site}/jira/software/projects/KAN/board)'),
        ('Confluence', f'[DOD space]({site}/wiki/spaces/DOD)'),
        ('Core design', f'[GCD]({site}/wiki/spaces/DOD/pages/229540) · [GDD]({site}/wiki/spaces/DOD/pages/262430)'),
        ('Decisions', f'[Decision database]({site}/wiki/spaces/DOD/database/327731)')]))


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
    if not await approve_ok(inter):return await reply(inter,'Reviewer permission required.')
    rows=pending(15)
    await reply_embed(inter, information_card('Pending approvals',
        'Open each proposal to inspect its complete exact payload.',
        [(f"#{x['id']} · {x['action']}", f"Submitted by {x['submitted_by']}") for x in rows] if rows else [('Queue', 'No pending proposals')]))


class ReviewView(discord.ui.View):
    def __init__(self, proposal_id: int):
        super().__init__(timeout=900)
        self.proposal_id = proposal_id

    async def interaction_check(self, inter: discord.Interaction) -> bool:
        if not await approve_ok(inter):
            await reply(inter, 'Reviewer permission required. Current server membership is checked for every action.')
            return False
        return True

    @discord.ui.button(label='I inspected the exact payload', style=discord.ButtonStyle.primary)
    async def acknowledge_button(self, inter: discord.Interaction, button: discord.ui.Button):
        await acknowledge_review(inter, self.proposal_id)

    @discord.ui.button(label='Approve', style=discord.ButtonStyle.success)
    async def approve_button(self, inter: discord.Interaction, button: discord.ui.Button):
        await run_approval(inter, self.proposal_id)

    @discord.ui.button(label='Reject', style=discord.ButtonStyle.danger)
    async def reject_button(self, inter: discord.Interaction, button: discord.ui.Button):
        await run_rejection(inter, self.proposal_id)


async def acknowledge_review(inter: discord.Interaction, id: int):
    if not await approve_ok(inter): return await reply(inter, 'Reviewer permission required.')
    ok = confirm_review(id, f'discord:{inter.user.id}')
    await reply(inter, f'Proposal #{id}: ' + ('exact payload acknowledged. You may now approve.' if ok else 'open `/review` and inspect the current exact payload first.'))


@bot.tree.command(name='acknowledge',description='Confirm inspection of the complete current proposal payload')
async def acknowledge_cmd(inter: discord.Interaction, id: int):
    await acknowledge_review(inter, id)


@bot.tree.command(name='review',description='Read exact proposed write before approval (reviewer only)')
async def review(inter:discord.Interaction,id:int):
    if not await approve_ok(inter):return await reply(inter,'Reviewer permission required.')
    row=get(id)
    if not row:return await reply(inter,'Not found')
    exact = row['payload'].encode('utf-8')
    file = discord.File(io.BytesIO(exact), filename=f'proposal-{id}-exact.json', description='Complete exact proposed write payload')
    await reply_embed(inter, proposal_card(row, reviewer=f'<@{inter.user.id}>'), file=file,
                      view=ReviewView(id) if row['status'] == 'pending' else None)
    if row['status'] == 'pending':
        mark_shown(id, f'discord:{inter.user.id}', payload_digest(row['payload']))


async def run_approval(inter: discord.Interaction, id: int):
    if not await approve_ok(inter): return await reply(inter,'Reviewer permission required.')
    await inter.response.defer(ephemeral=True)
    if not await approve_ok(inter): return await reply(inter,'Reviewer permission changed; approval stopped.')
    claimed=claim(id,f'discord:{inter.user.id}')
    if not claimed:return await reply(inter,'Approval blocked. Inspect and acknowledge the current exact payload with `/review`, or this proposal has already been processed.')
    try:
        output=await asyncio.to_thread(execute,claimed['action'],json.loads(claimed['payload']))
        finish(id,'approved',output)
        await reply_embed(inter, proposal_card(get(id), reviewer=f'<@{inter.user.id}>', result=output))
    except Exception as exc:
        finish(id,'failed',str(exc))
        await reply_embed(inter, proposal_card(get(id), reviewer=f'<@{inter.user.id}>', result='Execution failed. Check Atlassian before proposing again.'))


@bot.tree.command(name='approve',description='Execute one reviewed proposal against Jira/Confluence (reviewer only)')
async def approve(inter:discord.Interaction,id:int):
    await run_approval(inter,id)


async def run_rejection(inter: discord.Interaction, id: int):
    if not await approve_ok(inter):return await reply(inter,'Reviewer permission required.')
    ok=reject(id,f'discord:{inter.user.id}')
    if ok:
        await reply_embed(inter, proposal_card(get(id), reviewer=f'<@{inter.user.id}>', result='Rejected; no Atlassian write.'))
    else:
        await reply(inter,f'Proposal #{id} not pending / already processed.')


@bot.tree.command(name='reject',description='Reject one pending proposal (reviewer only)')
async def reject_cmd(inter:discord.Interaction,id:int):
    await run_rejection(inter,id)


def main():
    bot.run(CFG.discord_token,log_handler=None)


if __name__=='__main__':main()
