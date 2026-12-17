"""Standard Discord embed layouts. Exact proposal data is delivered separately."""
from datetime import datetime, timezone
import json
import re
import discord
from .config import CFG

BLUE = 0x3273C4
AMBER = 0xD99424
GREEN = 0x28865A
RED = 0xB74747


def _field(value, limit=1024):
    text = str(value or '—')
    return text if len(text) <= limit else text[:limit - 35] + '… (see exact payload attachment)'


def _notes_section(notes: str, names: tuple[str, ...]) -> str:
    lines = str(notes or '').splitlines()
    for index, line in enumerate(lines):
        heading = re.sub(r'^[#*\s-]+', '', line).rstrip(': ').casefold()
        if heading in names:
            selected = []
            for part in lines[index + 1:]:
                if not part.strip() and selected:
                    break
                selected.append(part)
            return '\n'.join(selected).strip()
    return ''


def proposal_card(row: dict, reviewer: str = '', result: str = '') -> discord.Embed:
    payload = json.loads(row['payload'])
    action = row['action']
    target = payload.get('issue_key') or payload.get('page_id') or ('New Jira task' if action == 'jira_create' else 'New Confluence page')
    if str(target).startswith('KAN-') and CFG.atlassian_site:
        target_url = f'{CFG.atlassian_site}/browse/{target}'
    elif str(target).isdecimal() and CFG.atlassian_site:
        target_url = f'{CFG.atlassian_site}/wiki/pages/viewpage.action?pageId={target}'
    else:
        target_url = None
    embed = discord.Embed(title=f"Proposal #{row['id']} · {action.replace('_', ' ').title()}",
                          description='Review the attached **complete exact JSON payload**, then acknowledge it before approval.',
                          color=AMBER if row['status'] == 'pending' else GREEN if row['status'] == 'approved' else RED)
    embed.add_field(name='Status', value=row['status'].title(), inline=True)
    embed.add_field(name='Target', value=f'[{target}]({target_url})' if target_url else _field(target, 256), inline=True)
    embed.add_field(name='Submitted by', value=_field(row['submitted_by'], 256), inline=True)
    embed.add_field(name='Summary', value=_field(payload.get('summary') or payload.get('title') or payload.get('description') or payload.get('comment') or payload.get('text') or payload.get('notes') or payload.get('status')), inline=False)
    for label, keys, headings in [('Working decisions', ('working_decisions', 'decisions'), ('working decisions','decisions','agreed')),
                                  ('Open questions', ('open_questions', 'questions'), ('open questions','questions','unresolved questions'))]:
        value = next((payload[k] for k in keys if payload.get(k)), None) or _notes_section(payload.get('notes',''), headings)
        embed.add_field(name=label, value=_field(value), inline=False)
    embed.add_field(name='Affected fields', value=', '.join(sorted(payload)) or '—', inline=False)
    if reviewer:
        embed.add_field(name='Reviewer', value=reviewer, inline=True)
    if result:
        embed.add_field(name='Action result', value=_field(result), inline=False)
    embed.set_footer(text='Delivery or Die · Jira/Confluence approval gate')
    embed.timestamp = datetime.now(timezone.utc)
    return embed


def information_card(title: str, description: str, fields: list[tuple[str, str]] | None = None) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=BLUE, timestamp=datetime.now(timezone.utc))
    for label, value in fields or []:
        embed.add_field(name=label, value=_field(value), inline=False)
    embed.set_footer(text='Delivery or Die')
    return embed
