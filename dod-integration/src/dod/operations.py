"""Allowlisted write dispatcher; never invoke without queue.claim and human approval."""
from .atlassian import Atlassian, ISSUE_RE, PAGE_RE
from .config import CFG


def validate_action(action, payload):
    if not isinstance(payload, dict): raise ValueError('Invalid payload')
    if action=='jira_create':
        if not (3<=len(payload.get('summary',''))<=180): raise ValueError('Invalid issue summary')
        if not (5<=len(payload.get('description',''))<=6500): raise ValueError('Invalid issue description')
        parent=payload.get('parent_key','')
        if parent and not ISSUE_RE.fullmatch(parent): raise ValueError('Only KAN parent keys supported')
    elif action=='jira_update':
        if not ISSUE_RE.fullmatch(payload.get('issue_key','')): raise ValueError('Only KAN issues')
        if not (5<=len(payload.get('description',''))<=6500): raise ValueError('Invalid replacement description')
    elif action=='jira_transition':
        if not ISSUE_RE.fullmatch(payload.get('issue_key','')): raise ValueError('Only KAN issues')
        if not (2<=len(payload.get('status',''))<=60): raise ValueError('Invalid new status')
    elif action=='jira_comment':
        if not ISSUE_RE.fullmatch(payload.get('issue_key','')): raise ValueError('Only KAN issues')
        if not (1<=len(payload.get('comment',''))<=6500): raise ValueError('Invalid comment')
    elif action in ('confluence_meeting','confluence_decision'):
        if not (3<=len(payload.get('title',''))<=180): raise ValueError('Invalid page title')
        if not (5<=len(payload.get('notes',''))<=9500): raise ValueError('Invalid notes')
    elif action=='confluence_append':
        if not PAGE_RE.fullmatch(str(payload.get('page_id',''))): raise ValueError('Invalid page ID')
        if not (1<=len(payload.get('text',''))<=6500): raise ValueError('Invalid append text')
        if str(payload['page_id'])=='229540': raise ValueError('Approved GCD is protected')
    else: raise ValueError('Unknown action')


def execute(action,payload):
    validate_action(action,payload)
    api=Atlassian()
    if action=='jira_create': return api.create_issue(payload['summary'],payload['description'],payload.get('parent_key',''))
    if action=='jira_update': return api.update_issue_description(payload['issue_key'],payload['description'])
    if action=='jira_transition': return api.transition_issue(payload['issue_key'],payload['status'])
    if action=='jira_comment': return api.add_comment(payload['issue_key'],payload['comment'])
    if action=='confluence_meeting': return api.create_page(payload['title'],payload['notes'],CFG.meetings_parent_id)
    if action=='confluence_decision': return api.create_page(payload['title'],payload['notes'],CFG.decisions_parent_id)
    if action=='confluence_append': return api.append_page(str(payload['page_id']),payload['text'])
    raise ValueError('Unknown action')
