"""Offline UI v2 regression tests: python -m unittest discover -s tests -v."""
import asyncio
import base64
import json
import sys
import tempfile
import threading
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch, AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from dod import config, queue
from dod.rich_content import render_post, chunks, image_bytes, content_digest, template_outline, TEMPLATES
from dod import discord_actions as actions

GID = 1582649271696629803
DEV_ROLE = 1582651180969107466


class EmbedTests(unittest.TestCase):
    def test_description_and_sections_preserve_every_character(self):
        description = ('A long paragraph with punctuation. ' * 1000) + '\nFinal line.'
        section = 'Gameplay ' * 1800
        embeds = render_post(channel_name='gameplay-design', title='Briefing', description=description,
                             sections=[{'title':'Details','text':section}], revision='v2')
        self.assertEqual(''.join(e['description'] for e in embeds if e['description'] != 'Gameplay'), description)
        self.assertEqual(''.join(f['value'] for e in embeds for f in e['fields'] if f['name'] == 'Details'), section)
        self.assertTrue(all(len(e['description']) <= 4096 and len(e['fields']) <= 25 for e in embeds))
        self.assertTrue(all(sum(len(f['name']) + len(f['value']) for f in e['fields']) + len(e['title']) + len(e['description']) + len(e['footer']['text']) <= 6000 for e in embeds))

    def test_all_templates_render_and_no_unsafe_links(self):
        for name in TEMPLATES:
            with self.subTest(name=name):
                cards = render_post(channel_name=name,title='Project update',description='A readable briefing.',
                    links=[{'label':'Working GDD','url':'https://example.org/gdd'}])
                self.assertEqual(len(cards),1)
                self.assertEqual(cards[0]['fields'][0]['name'],'Link')
                self.assertTrue(template_outline(name)['suggested_sections'])
        for url in ('http://example.org', 'https://user:pass@example.org', 'javascript:alert(1)'):
            with self.assertRaises(ValueError):
                render_post(channel_name='general',title='x',description='y',image_url=url,image_description='Alt')

    def test_limits_and_image_validation(self):
        with self.assertRaises(ValueError):
            render_post(channel_name='general',title='x' * 221,description='text')
        with self.assertRaises(ValueError):
            render_post(channel_name='general',title='x',description='text',image_url='https://example.org/a.png')
        with self.assertRaises(ValueError):
            image_bytes('not-base64', 'card.png')
        self.assertEqual(''.join(chunks('word ' * 2000, 3500)), 'word ' * 2000)

    def test_digest_ignores_presentation_timestamp(self):
        first=render_post(channel_name='general',title='x',description='same')
        second=render_post(channel_name='general',title='x',description='same')
        second[0]['timestamp']='tomorrow'
        self.assertEqual(content_digest(first),content_digest(second))

    def test_every_permitted_channel_has_offline_preview(self):
        examples = Path(__file__).resolve().parents[1] / 'examples'
        channels = json.loads((examples / 'permitted_channels_snapshot.json').read_text(encoding='utf-8'))
        previews = json.loads((examples / 'all_permitted_channel_previews.json').read_text(encoding='utf-8'))
        self.assertEqual(len(channels),25)
        self.assertEqual({c['id'] for c in channels},{p['channel_id'] for p in previews})
        self.assertEqual(len({c['id'] for c in channels}),len(channels))
        self.assertTrue(all(p['embeds'] and p['embeds'][0]['title'] for p in previews))


class ApprovalQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.cfg=patch.object(queue,'CFG',types.SimpleNamespace(db=str(Path(self.temp.name)/'queue.sqlite3')))
        self.cfg.start()
        self.addCleanup(self.cfg.stop)
        self.addCleanup(self.temp.cleanup)

    def proposal(self):
        return queue.enqueue('jira_update',{'issue_key':'KAN-7','description':'Full text ' * 1000},'test')

    def test_exact_current_payload_required_and_audited(self):
        pid=self.proposal()
        reviewer='discord:42'
        self.assertIsNone(queue.claim(pid,reviewer))
        digest=queue.payload_digest(queue.get(pid)['payload'])
        self.assertFalse(queue.mark_shown(pid,reviewer,'wrong'))
        self.assertTrue(queue.mark_shown(pid,reviewer,digest))
        self.assertIsNone(queue.claim(pid,reviewer))
        self.assertTrue(queue.confirm_review(pid,reviewer))
        self.assertIsNone(queue.claim(pid,'discord:43'))
        self.assertIsNotNone(queue.claim(pid,reviewer))
        self.assertIsNone(queue.claim(pid,reviewer))
        queue.finish(pid,'approved','KAN-7 updated')
        with queue.connection() as db:
            events=[r['event'] for r in db.execute('SELECT event FROM approval_audit WHERE proposal_id=? ORDER BY id',(pid,))]
        self.assertEqual(events,['staged','review_shown','review_confirmed','claimed','approved'])

    def test_payload_change_revokes_ack_and_restart_persists(self):
        pid=self.proposal(); reviewer='discord:42'
        self.assertTrue(queue.mark_shown(pid,reviewer,queue.payload_digest(queue.get(pid)['payload'])))
        self.assertTrue(queue.confirm_review(pid,reviewer))
        with queue.connection() as db:
            db.execute('UPDATE pending SET payload=? WHERE id=?',(json.dumps({'issue_key':'KAN-7','description':'changed'}),pid))
        self.assertIsNone(queue.claim(pid,reviewer))
        self.assertFalse(queue.confirm_review(pid,reviewer))
        self.assertTrue(queue.mark_shown(pid,reviewer,queue.payload_digest(queue.get(pid)['payload'])))
        self.assertTrue(queue.confirm_review(pid,reviewer))
        self.assertIsNotNone(queue.claim(pid,reviewer))

    def test_concurrent_claim_and_repeat_reject(self):
        pid=self.proposal(); reviewer='discord:42'
        queue.mark_shown(pid,reviewer,queue.payload_digest(queue.get(pid)['payload']))
        queue.confirm_review(pid,reviewer)
        outcomes=[]
        threads=[threading.Thread(target=lambda: outcomes.append(queue.claim(pid,reviewer))) for _ in range(8)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(sum(x is not None for x in outcomes),1)
        self.assertFalse(queue.reject(pid,reviewer))


class RoleTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_role_membership_and_guild_each_action(self):
        config.CFG=replace(config.CFG,discord_token='unit-test-token',discord_guild=GID,
                           approver_role_ids=frozenset({DEV_ROLE}),approver_ids=frozenset({44}))
        from dod import discord_bot
        member=types.SimpleNamespace(id=42,roles=[types.SimpleNamespace(id=DEV_ROLE)])
        async def fetch_member(_):return member
        guild=types.SimpleNamespace(owner_id=1,fetch_member=fetch_member)
        inter=types.SimpleNamespace(guild_id=GID,guild=guild,user=types.SimpleNamespace(id=42))
        with patch.object(discord_bot,'CFG',config.CFG):
            self.assertTrue(await discord_bot.approve_ok(inter))
            member.roles=[]
            self.assertFalse(await discord_bot.approve_ok(inter))
            inter.user.id=44
            member.id=44
            self.assertTrue(await discord_bot.approve_ok(inter))
            inter.user.id=1
            member.id=1
            self.assertTrue(await discord_bot.approve_ok(inter))
            inter.guild_id=999
            self.assertFalse(await discord_bot.approve_ok(inter))

    async def test_review_delivers_exact_payload_without_truncation(self):
        config.CFG=replace(config.CFG,discord_token='unit-test-token',discord_guild=GID)
        from dod import discord_bot
        payload=json.dumps({'issue_key':'KAN-7','description':'A' * 12000},ensure_ascii=False)
        row={'id':42,'action':'jira_update','payload':payload,'submitted_by':'test','status':'pending'}
        captured={}
        async def capture(_,embed,**kwargs):
            captured['file']=kwargs['file'].fp.read()
            captured['embed']=embed
        inter=types.SimpleNamespace(user=types.SimpleNamespace(id=44))
        with patch.object(discord_bot,'approve_ok',AsyncMock(return_value=True)), \
             patch.object(discord_bot,'get',return_value=row), \
             patch.object(discord_bot,'reply_embed',capture), \
             patch.object(discord_bot,'mark_shown',return_value=True) as shown:
            await discord_bot.review.callback(inter,42)
        self.assertEqual(captured['file'],payload.encode('utf-8'))
        self.assertIn('complete exact JSON payload',captured['embed'].description)
        shown.assert_called_once_with(42,'discord:44',queue.payload_digest(payload))


class RichPostTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dbpatch=patch.object(queue,'CFG',types.SimpleNamespace(db=str(Path(self.temp.name)/'posts.sqlite3')))
        self.dbpatch.start();self.addCleanup(self.dbpatch.stop)
        self.gid=GID; self.cid='555555555555555555'; self.admin='666666666666666666'
        self.category={'id':'333333333333333333','guild_id':str(GID),'name':'Team HQ','type':4,'permission_overwrites':[]}
        self.protected={'id':'444444444444444444','guild_id':str(GID),'name':'Administrations','type':4,'permission_overwrites':[]}
        self.normal={'id':self.cid,'guild_id':str(GID),'parent_id':self.category['id'],'name':'project-overview','type':0,'permission_overwrites':[]}
        self.blocked={'id':self.admin,'guild_id':str(GID),'parent_id':self.protected['id'],'name':'private','type':0,'permission_overwrites':[]}
        self.channels=[self.category,self.protected,self.normal,self.blocked]
        fake=types.SimpleNamespace(discord_actions_enabled=True,history_enabled=True,history_mode='all_except',
            discord_guild=GID,discord_token='fake',allowed_channel_ids=frozenset(),
            blocked_channel_ids=frozenset({int(self.admin)}),blocked_category_ids=frozenset({int(self.protected['id'])}))
        self.cfgpatch=patch.object(actions,'CFG',fake)
        self.cfgpatch.start();self.addCleanup(self.cfgpatch.stop)
        self.action=actions.DiscordActions();self.calls=[];self.author='777777777777777777'
        def api(method,path,**kw):
            self.calls.append((method,path,kw))
            if path=='/users/@me':return {'id':'777777777777777777'}
            if path==f'/guilds/{GID}/channels':return self.channels
            if path==f'/guilds/{GID}/roles':return [
                {'id':str(GID),'name':'@everyone','permissions':str((1<<10)|(1<<16))},
                {'id':'222222222222222222','name':'Developer','permissions':'0'}]
            if method=='GET' and '/messages/' in path:return {'id':'888888888888888888','author':{'id':self.author}}
            if method=='POST' and path.endswith('/messages'):return {'id':'888888888888888888'}
            if method=='PATCH' and '/messages/' in path:return {'id':'888888888888888888'}
            raise AssertionError(f'Unexpected {method} {path}')
        self.action._call=api

    def call(self,channel=None,**extra):
        return self.action.rich_post(channel or self.cid,'overview-v2','Project briefing','A clear summary.',
            revision='2',**extra)

    def test_preview_no_write_and_protected_denied(self):
        self.assertEqual(self.call()['status'],'preview')
        self.assertFalse(any(method in ('POST','PATCH') for method,_,_ in self.calls))
        with self.assertRaises(PermissionError):self.call(self.admin)
        moved=dict(self.blocked,parent_id=self.category['id'],name='ordinary')
        self.channels=[self.category,self.protected,self.normal,moved]
        with self.assertRaises(PermissionError):self.call(self.admin)

    def test_publish_idempotent_and_edit_own_only(self):
        first=self.call(dry_run=False)
        self.assertEqual(first['status'],'published')
        again=self.call(dry_run=False)
        self.assertEqual(again['status'],'unchanged')
        self.assertEqual(sum(m=='POST' for m,_,_ in self.calls),1)
        self.assertEqual(self.action.rich_post(self.cid,'overview-v2','Project briefing','Revised text.',revision='3',dry_run=False)['status'],'updated')
        self.assertEqual(sum(m=='PATCH' for m,_,_ in self.calls),1)
        self.author='999999999999999999'
        with self.assertRaises(PermissionError):
            self.action.rich_post(self.cid,'overview-v2','Project briefing','Another revision.',revision='4',dry_run=False)

    def test_missing_permission_and_uncertain_send_fail_closed(self):
        def denied(method,path,**kw):
            if method=='POST':raise PermissionError('Discord denies SEND_MESSAGES')
            return self.action_api(method,path,**kw)
        original=self.action._call
        self.action_api=original
        self.action._call=denied
        with self.assertRaises(PermissionError):self.call(dry_run=False)
        self.action._call=original
        with self.assertRaises(RuntimeError):self.call(dry_run=False)
        self.assertEqual(sum(m=='POST' for m,_,_ in self.calls),0)

    def test_attached_image_cannot_be_orphaned_by_update(self):
        encoded=base64.b64encode(b'\x89PNG\r\n\x1a\nmock-image').decode()
        first=self.call(dry_run=False,image_base64=encoded,image_filename='briefing.png',
                        image_description='A diagram of the project flow')
        self.assertEqual(first['status'],'published')
        with self.assertRaises(ValueError):
            self.action.rich_post(self.cid,'overview-v2','Project briefing','Revised text.',revision='3',dry_run=False)
        with queue.connection() as db:
            state=db.execute('SELECT state FROM rich_posts WHERE channel_id=? AND post_key=?',
                             (self.cid,'overview-v2')).fetchone()['state']
        self.assertEqual(state,'published')
