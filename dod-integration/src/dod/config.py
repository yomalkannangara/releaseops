"""Environment configuration. Fail closed for authorization and remote access."""
from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / '.env')


def ids(name: str) -> set[int]:
    out: set[int] = set()
    for value in os.getenv(name, '').split(','):
        if value.strip():
            number = int(value.strip())
            if number <= 0:
                raise ValueError(f'{name} must contain positive Discord IDs')
            out.add(number)
    return out


@dataclass(frozen=True)
class Config:
    discord_token: str = os.getenv('DISCORD_BOT_TOKEN', '')
    discord_guild: int = int(os.getenv('DISCORD_GUILD_ID', '0'))
    discord_app: int = int(os.getenv('DISCORD_APPLICATION_ID', '0'))
    team_ids: frozenset[int] = frozenset(ids('TEAM_USER_IDS'))
    approver_ids: frozenset[int] = frozenset(ids('APPROVER_USER_IDS'))
    approver_role_ids: frozenset[int] = frozenset(ids('DISCORD_APPROVER_ROLE_IDS'))
    community_enabled: bool = os.getenv('DOD_COMMUNITY_ENABLED', 'false').lower() == 'true'
    community_moderator_role_id: int = int(os.getenv('DOD_MODERATOR_ROLE_ID') or '0')
    community_welcome_id: int = int(os.getenv('DOD_WELCOME_CHANNEL_ID') or '1582653945875013682')
    community_boost_id: int = int(os.getenv('DOD_BOOST_CHANNEL_ID') or '1582975344300920863')
    history_enabled: bool = os.getenv('ENABLE_CHANNEL_HISTORY', 'false').lower() == 'true'
    allowed_channel_ids: frozenset[int] = frozenset(ids('DISCORD_ALLOWED_CHANNEL_IDS'))
    history_mode: str = os.getenv('DISCORD_HISTORY_MODE', 'allowlist').lower().strip()
    blocked_channel_ids: frozenset[int] = frozenset(ids('DISCORD_BLOCKED_CHANNEL_IDS'))
    blocked_category_ids: frozenset[int] = frozenset(ids('DISCORD_BLOCKED_CATEGORY_IDS'))
    discord_actions_enabled: bool = os.getenv('DISCORD_ACTIONS_ENABLED', 'false').lower() == 'true'
    approval_channel_id: int = int(os.getenv('DISCORD_APPROVAL_CHANNEL_ID') or '0')
    atlassian_site: str = os.getenv('ATLASSIAN_SITE', '').rstrip('/')
    atlassian_email: str = os.getenv('ATLASSIAN_EMAIL', '')
    atlassian_token: str = os.getenv('ATLASSIAN_API_TOKEN', '')
    jira_project: str = os.getenv('JIRA_PROJECT_KEY', 'KAN')
    confluence_space_id: str = os.getenv('CONFLUENCE_SPACE_ID', '65797')
    meetings_parent_id: str = os.getenv('CONFLUENCE_MEETINGS_PARENT_ID', '98355')
    decisions_parent_id: str = os.getenv('CONFLUENCE_DECISIONS_PARENT_ID', '262344')
    gdd_page_id: str = os.getenv('GDD_PAGE_ID', '262430')
    public_base_url: str = os.getenv('PUBLIC_BASE_URL', '').rstrip('/')
    github_client_id: str = os.getenv('GITHUB_OAUTH_CLIENT_ID', '')
    github_client_secret: str = os.getenv('GITHUB_OAUTH_CLIENT_SECRET', '')
    github_allowlist: frozenset[str] = frozenset(v.strip().lower() for v in os.getenv('MCP_ALLOWED_GITHUB_USERS', '').split(',') if v.strip())
    mcp_port: int = int(os.getenv('MCP_PORT', '8000'))
    ollama_enabled: bool = os.getenv('OLLAMA_ENABLED', 'false').lower() == 'true'
    ollama_url: str = os.getenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
    ollama_model: str = os.getenv('OLLAMA_MODEL', 'qwen2.5:7b')
    db: str = os.getenv('DATABASE_PATH', './data/dod.sqlite3')


CFG = Config()


def check_atlassian_config() -> None:
    if not (CFG.atlassian_email and CFG.atlassian_token and CFG.atlassian_site.startswith('https://')):
        raise RuntimeError('Set ATLASSIAN_SITE, ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN in .env')
    if CFG.jira_project != 'KAN' or CFG.confluence_space_id != '65797':
        raise RuntimeError('This build is restricted to Jira KAN and Confluence DOD (space 65797).')
