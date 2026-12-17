"""Offline previews from a snapshot returned by list_discord_channels(). No network or posts."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dod.rich_content import render_post, template_outline

channels = json.loads((Path(__file__).parent / 'permitted_channels_snapshot.json').read_text(encoding='utf-8'))
previews = []
for channel in channels:
    name = channel['name']
    outline = template_outline(name)
    embeds = render_post(channel_name=name,
        title=f'Delivery or Die · {name.replace("-", " ").title()}',
        description='Layout preview only. Replace this sample text with verified project content before any live publication.',
        sections=[{'title':heading,'text':f'Sample {outline["template"].lower()} content for {heading.lower()}; verify facts before publication.'}
                  for heading in outline['suggested_sections']],
        links=[{'label':'DOD Confluence space','url':'https://yomalkannangara.atlassian.net/wiki/spaces/DOD'}],
        revision='preview-v2')
    previews.append({'channel_id':channel['id'],'channel_name':name,'outline':outline,'embeds':embeds})
output = Path(__file__).parent / 'all_permitted_channel_previews.json'
output.write_text(json.dumps(previews,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(f'Generated {len(previews)} offline channel previews in {output.name}')
