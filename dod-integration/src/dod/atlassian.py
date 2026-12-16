"""Restricted Atlassian REST integration. Every write must be approved in Discord."""
import html
import re
from urllib.parse import quote
import httpx
from .config import CFG, check_atlassian_config

ISSUE_RE = re.compile(r'^KAN-\d{1,7}$')
PAGE_RE = re.compile(r'^\d{1,19}$')


def adf(text: str):
    """Convert ordinary text to Jira Atlassian Document Format without interpreting markup."""
    blocks = []
    for line in text.splitlines() or ['']:
        blocks.append({'type': 'paragraph', 'content': [{'type': 'text', 'text': line[:10000]}] if line else []})
    return {'version': 1, 'type': 'doc', 'content': blocks}


def storage(text: str) -> str:
    """Escape all untrusted meeting/user content; preserve paragraph breaks."""
    return ''.join('<p>' + html.escape(line or ' ') + '</p>' for line in text.splitlines()) or '<p> </p>'


class Atlassian:
    def __init__(self, client: httpx.Client | None = None):
        check_atlassian_config()
        self.client = client or httpx.Client(auth=(CFG.atlassian_email, CFG.atlassian_token), timeout=25, headers={'Accept':'application/json','Content-Type':'application/json'})

    def request(self, method: str, path: str, *, body=None, params=None):
        response = self.client.request(method, CFG.atlassian_site + path, json=body, params=params)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Never return Atlassian's error body, which can contain private content.
            raise RuntimeError(f'Atlassian returned HTTP {response.status_code} for {method} {path.split("?")[0]}') from exc
        return response.json() if response.content else {}

    def jira_issue(self, key):
        if not ISSUE_RE.fullmatch(key): raise ValueError('Only issues in project KAN are allowed')
        result = self.request('GET', f'/rest/api/3/issue/{key}', params={'fields':'summary,status,description,assignee,issuetype'})
        fields=result.get('fields',{})
        return {'key': key, 'summary': fields.get('summary'), 'status': (fields.get('status') or {}).get('name'), 'url':CFG.atlassian_site+'/browse/'+key}

    def search_issues(self, query='', limit=15):
        # Jira /search/jql requires modern endpoint and supports only project-scoped JQL.
        jql = f'project = {CFG.jira_project} ORDER BY updated DESC'
        result = self.request('GET', '/rest/api/3/search/jql', params={'jql':jql,'maxResults':max(1,min(limit,30)),'fields':'summary,status'})
        return [{'key':x['key'],'summary':x['fields']['summary'],'status':x['fields']['status']['name']} for x in result.get('issues',[]) if query.lower() in (x['fields'].get('summary') or '').lower()]

    def create_issue(self, summary, description, parent_key=''):
        if not (3 <= len(summary) <= 180): raise ValueError('Issue title must be 3–180 characters')
        fields={'project':{'key':CFG.jira_project}, 'issuetype':{'name':'Task'}, 'summary':summary,'description':adf(description)}
        if parent_key:
            if not ISSUE_RE.fullmatch(parent_key): raise ValueError('Invalid KAN epic/task parent')
            fields['parent']={'key':parent_key}
        result=self.request('POST','/rest/api/3/issue',body={'fields':fields})
        return CFG.atlassian_site+'/browse/'+result['key']

    def update_issue_description(self, issue_key, description):
        self.jira_issue(issue_key)
        self.request('PUT', f'/rest/api/3/issue/{issue_key}', body={'fields': {'description': adf(description)}})
        return CFG.atlassian_site+'/browse/'+issue_key

    def transition_issue(self, issue_key, target_status):
        self.jira_issue(issue_key)
        options=self.request('GET',f'/rest/api/3/issue/{issue_key}/transitions').get('transitions',[])
        matches=[t for t in options if t.get('to',{}).get('name','').lower()==target_status.strip().lower()]
        if len(matches)!=1:
            available=', '.join(str(t.get('to',{}).get('name')) for t in options)
            raise ValueError('Requested transition unavailable. Allowed now: '+available[:200])
        self.request('POST',f'/rest/api/3/issue/{issue_key}/transitions',body={'transition':{'id':matches[0]['id']}})
        return CFG.atlassian_site+'/browse/'+issue_key

    def add_comment(self, issue_key, comment):
        self.jira_issue(issue_key)  # validates and checks existence
        self.request('POST',f'/rest/api/3/issue/{issue_key}/comment',body={'body':adf(comment)})
        return CFG.atlassian_site+'/browse/'+issue_key

    def get_page(self, page_id):
        if not PAGE_RE.fullmatch(str(page_id)): raise ValueError('Invalid Confluence page ID')
        result=self.request('GET', f'/wiki/api/v2/pages/{page_id}', params={'body-format':'storage'})
        if str(result.get('spaceId')) != CFG.confluence_space_id:
            raise PermissionError('Only DOD Confluence space pages may be read or edited')
        return result

    def create_page(self, title, text, parent_id):
        if str(parent_id) not in {CFG.meetings_parent_id,CFG.decisions_parent_id}:
            raise PermissionError('Pages can be created only under Meetings or Decision Register')
        if not (3<=len(title)<=180): raise ValueError('Page title length out of range')
        data={'spaceId':CFG.confluence_space_id,'status':'current','title':title,'parentId':str(parent_id),'body':{'representation':'storage','value':storage(text)}}
        page=self.request('POST','/wiki/api/v2/pages',body=data)
        return CFG.atlassian_site+'/wiki/spaces/DOD/pages/'+str(page['id'])

    def append_page(self, page_id, text):
        # Existing approved GCD intentionally protected against bot edits.
        if str(page_id) == '229540': raise PermissionError('Approved GCD is read-only through this bot')
        page=self.get_page(page_id)
        current=(page.get('body',{}).get('storage') or {}).get('value')
        if current is None: raise RuntimeError('Cannot safely fetch existing storage representation')
        if len(current)>750000: raise ValueError('Document too large for safe append')
        payload={'id':str(page_id),'status':'current','title':page['title'], 'body':{'representation':'storage','value':current+storage(text)},'version':{'number':int(page['version']['number'])+1,'message':'DOD bot approved append'}}
        self.request('PUT', f'/wiki/api/v2/pages/{page_id}',body=payload)
        return CFG.atlassian_site+'/wiki/spaces/DOD/pages/'+str(page_id)
