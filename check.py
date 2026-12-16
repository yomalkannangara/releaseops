"""No secrets are ever printed by this health check."""
import sys
from .config import CFG
from .queue import connection

def main():
    print('DOD integration — configuration check (no network writes)')
    checks={
        'Existing Discord token':bool(CFG.discord_token),
        'Existing Discord guild ID':CFG.discord_guild>0,
        'Atlassian site HTTPS':CFG.atlassian_site.startswith('https://'),
        'Atlassian API email + token':bool(CFG.atlassian_email and CFG.atlassian_token),
        'Jira project KAN':CFG.jira_project=='KAN',
        'DOD space 65797':CFG.confluence_space_id=='65797',
        'Team user ID allowlist (optional for owner)':bool(CFG.team_ids),
        'Discord approver IDs (optional for owner)':bool(CFG.approver_ids),
        'MCP OAuth HTTPS URL':CFG.public_base_url.startswith('https://'),
        'MCP GitHub OAuth configured':bool(CFG.github_client_id and CFG.github_client_secret),
        'MCP GitHub user allowlist':bool(CFG.github_allowlist),
        'Local AI enabled':CFG.ollama_enabled,
    }
    for k,v in checks.items():print(('OK   ' if v else 'TODO ')+k)
    with connection() as db: db.execute('SELECT 1')
    print('OK   SQLite approval queue is accessible')
    print('\nBot and MCP may be started separately; MCP will refuse to run until OAuth is set.')

if __name__=='__main__':main()
