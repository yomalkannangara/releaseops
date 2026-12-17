"""Validated standard Discord embeds. Rendering never drops source text."""
import base64
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

TEMPLATES = {
    'project-overview': ('Project overview', 0x3273C4),
    'important-links': ('Important links', 0x3273C4),
    'roadmap': ('Roadmap', 0x6B55B6),
    'announcements': ('Announcement', 0xD99424),
    'meeting-discussions': ('Meeting notes', 0x6B55B6),
    'gameplay-design': ('Gameplay', 0x28865A),
    'delivery-and-progression': ('Deliveries & progression', 0x28865A),
    'combat-and-bosses': ('Combat & bosses', 0xB74747),
    'world-and-lore': ('World & lore', 0x755C9A),
    'programming': ('Technical update', 0x356888),
    'multiplayer': ('Technical update', 0x356888),
    'ui-ux': ('Technical update', 0x356888),
    'audio': ('Technical update', 0x356888),
    'art-and-animation': ('Team update', 0x356888),
    'build-releases': ('Team update', 0x356888),
    'bug-reports': ('Team update', 0x356888),
    'playtest-feedback': ('Team update', 0x356888),
    'daily-updates': ('Team update', 0x356888),
    'general': ('Team update', 0x356888),
    'welcome': ('Welcome', 0x3273C4),
    'server-rules': ('Server information', 0x3273C4),
    'off-topic': ('Team update', 0x356888),
    'ideas-and-suggestions': ('Ideas', 0x28865A),
    'jira-approvals': ('Approval notice', 0xD99424),
}
DEFAULT_TEMPLATE = ('Project update', 0x3273C4)

OUTLINES = {
    'project-overview': ('Project overview', ['Concept', 'Player experience', 'Current focus', 'Start here']),
    'important-links': ('Important links', ['Canonical documents', 'Working documents', 'Help and discussion']),
    'roadmap': ('Roadmap', ['Current milestone', 'Next milestone', 'Dependencies', 'Revision note']),
    'announcements': ('Announcement', ['What changed', 'Why it matters', 'Next step']),
    'meeting-discussions': ('Meeting', ['Agenda', 'Decisions', 'Open questions', 'Owners and actions']),
    'gameplay-design': ('Gameplay', ['Core loop', 'Player choices', 'Open design questions']),
    'delivery-and-progression': ('Deliveries and progression', ['Delivery flow', 'Progression', 'Balance questions']),
    'combat-and-bosses': ('Combat', ['Encounter goal', 'Mechanics', 'Playtest focus']),
    'world-and-lore': ('World and lore', ['Setting', 'Narrative hook', 'Canon status']),
    'ideas-and-suggestions': ('Ideas', ['Idea', 'Player value', 'Open questions']),
    'programming': ('Technical', ['Change', 'Impact', 'Validation', 'Next step']),
    'multiplayer': ('Technical', ['Change', 'Impact', 'Validation', 'Next step']),
    'ui-ux': ('Technical', ['Change', 'Impact', 'Validation', 'Next step']),
    'audio': ('Technical', ['Change', 'Impact', 'Validation', 'Next step']),
    'art-and-animation': ('Team', ['Update', 'Owner', 'Next step']),
    'build-releases': ('Team', ['Build', 'Changes', 'Validation', 'Known issues']),
    'bug-reports': ('Team', ['Issue', 'Reproduction', 'Impact', 'Owner']),
    'playtest-feedback': ('Team', ['Observation', 'Player impact', 'Suggested follow-up']),
    'daily-updates': ('Team', ['Update', 'Owner', 'Next step']),
    'general': ('Team', ['Update', 'Owner', 'Next step']),
    'welcome': ('Welcome', ['Project', 'Where to start', 'Community guidance']),
    'server-rules': ('Community', ['Expectations', 'Where to ask', 'Resources']),
    'off-topic': ('Team', ['Update', 'Owner', 'Next step']),
    'jira-approvals': ('Approval notice', ['Proposal', 'Review path', 'Status']),
}


def template_outline(channel_name: str) -> dict:
    kind, headings = OUTLINES.get(channel_name, ('Project update', ['Update', 'Next step']))
    return {'template':kind, 'suggested_sections':headings,
            'color':TEMPLATES.get(channel_name, DEFAULT_TEMPLATE)[1]}


def https_url(value: str) -> str:
    parsed = urlparse(value or '')
    if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.password or len(value) > 2048:
        raise ValueError('Links and images require an HTTPS URL without credentials')
    return value


def chunks(text: str, limit: int) -> list[str]:
    """Split at paragraph/line/word boundaries when possible, preserving every character."""
    if not text:
        return []
    out = []
    while len(text) > limit:
        cut = max(text.rfind('\n\n', 0, limit + 1), text.rfind('\n', 0, limit + 1),
                  text.rfind(' ', 0, limit + 1))
        if cut < limit // 2:
            cut = limit
        else:
            cut += 2 if text[cut:cut + 2] == '\n\n' else 1
        out.append(text[:cut])
        text = text[cut:]
    if text:
        out.append(text)
    return out


def image_bytes(encoded: str, filename: str) -> tuple[bytes, str]:
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}\.(png|jpe?g|webp|gif)', filename or '', re.I):
        raise ValueError('Image filename must end in png, jpg, webp or gif')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except Exception:
        raise ValueError('Image must be valid base64') from None
    if not raw or len(raw) > 8_000_000:
        raise ValueError('Image must be 1 byte to 8 MB')
    ext = filename.rsplit('.', 1)[-1].lower()
    if ext == 'png':
        valid = raw.startswith(b'\x89PNG\r\n\x1a\n')
    elif ext in ('jpg', 'jpeg'):
        valid = raw.startswith(b'\xff\xd8\xff')
    elif ext == 'webp':
        valid = raw.startswith(b'RIFF') and raw[8:12] == b'WEBP'
    else:
        valid = raw.startswith((b'GIF87a', b'GIF89a'))
    if not valid:
        raise ValueError('Image content does not match its filename')
    return raw, filename


def render_post(*, channel_name: str, title: str, description: str, sections: list[dict] | None = None,
                links: list[dict] | None = None, thumbnail_url: str = '', image_url: str = '',
                image_description: str = '', revision: str = '', image_filename: str = '') -> list[dict]:
    if not isinstance(title, str) or not title.strip() or len(title) > 220:
        raise ValueError('Title must be 1-220 characters')
    if not isinstance(description, str) or not description.strip() or len(description) > 40_000:
        raise ValueError('Description must be 1-40000 characters')
    if revision and (len(revision) > 80 or '\n' in revision):
        raise ValueError('Revision must be at most 80 characters on one line')
    sections = sections or []
    links = links or []
    if len(sections) > 40 or len(links) > 30:
        raise ValueError('Too many sections or links')
    if thumbnail_url:
        https_url(thumbnail_url)
    if image_url:
        https_url(image_url)
    if image_filename and image_url:
        raise ValueError('Use either an attached image or an image URL')
    if (image_url or image_filename) and (not image_description or len(image_description) > 500):
        raise ValueError('Images require a 1-500 character description')
    label, color = TEMPLATES.get(channel_name, DEFAULT_TEMPLATE)
    entries = [('description', value) for value in chunks(description, 3500)]
    for section in sections:
        if not isinstance(section, dict) or set(section) != {'title', 'text'}:
            raise ValueError('Each section requires title and text')
        name, body = section['title'], section['text']
        if not isinstance(name, str) or not name.strip() or len(name) > 220 or not isinstance(body, str) or not body:
            raise ValueError('Invalid section')
        for part in chunks(body, 900):
            entries.append((name, part))
    for link in links:
        if not isinstance(link, dict) or set(link) != {'label', 'url'} or not isinstance(link['label'], str) or not link['label'].strip() or len(link['label']) > 120:
            raise ValueError('Each link requires label and HTTPS URL')
        url = https_url(link['url'])
        if len(url) > 800:
            raise ValueError('Link URL must be at most 800 characters to fit a Discord field')
        safe_label = link['label'].replace('[', '\\[').replace(']', '\\]')
        entries.append(('Link', f'[{safe_label}]({url})'))
    embeds = []
    for kind, value in entries:
        if kind == 'description':
            embeds.append({'title': title if not embeds else f'{title} · continued',
                           'description': value, 'color': color, 'fields': []})
        else:
            if not embeds:
                embeds.append({'title': title, 'description': label, 'color': color, 'fields': []})
            current = embeds[-1]
            used = len(current['title']) + len(current['description']) + sum(len(f['name']) + len(f['value']) for f in current['fields'])
            if len(current['fields']) >= 20 or used + len(kind) + len(value) > 5500:
                current = {'title': f'{title} · continued', 'description': label, 'color': color, 'fields': []}
                embeds.append(current)
            current['fields'].append({'name': kind, 'value': value, 'inline': False})
    if len(embeds) > 30:
        raise ValueError('Post would exceed 30 Discord messages')
    stamp = datetime.now(timezone.utc).isoformat()
    for embed in embeds:
        embed['timestamp'] = stamp
        embed['footer'] = {'text': f'Delivery or Die · {label}' + (f' · rev {revision}' if revision else '')}
    if thumbnail_url:
        embeds[0]['thumbnail'] = {'url': thumbnail_url}
    if image_url or image_filename:
        last = embeds[-1]
        used = len(last['title']) + len(last['description']) + len(last['footer']['text']) + sum(len(f['name']) + len(f['value']) for f in last['fields'])
        if len(last['fields']) >= 25 or used + len('Image description') + len(image_description) > 6000:
            last = {'title': f'{title} · image', 'description':label, 'color':color, 'fields':[],
                    'timestamp':stamp, 'footer':{'text':f'Delivery or Die · {label}'}}
            embeds.append(last)
        last['image'] = {'url': image_url or f'attachment://{image_filename}'}
        last['fields'].append({'name': 'Image description', 'value': image_description, 'inline': False})
    if len(embeds) > 30:
        raise ValueError('Post would exceed 30 Discord messages')
    # One embed per message keeps the 6000-character combined embed budget simple.
    for embed in embeds:
        total = len(embed['title']) + len(embed['description']) + len(embed['footer']['text']) + sum(len(f['name']) + len(f['value']) for f in embed['fields'])
        if (len(embed['title']) > 256 or len(embed['description']) > 4096 or len(embed['fields']) > 25 or
                any(len(f['name']) > 256 or len(f['value']) > 1024 for f in embed['fields']) or total > 6000):
            raise ValueError('Rendered card exceeds a Discord embed limit')
    return embeds


def content_digest(embeds: list[dict]) -> str:
    # Timestamps are presentation-only; avoid new versions for identical content.
    stable = [{k: v for k, v in embed.items() if k != 'timestamp'} for embed in embeds]
    return hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
