#!/usr/bin/env python3
"""Read-only DOD startup diagnostics. Output is an allowlist of status codes.

Never print .env contents, journal lines, exception messages, or command stderr.
"""

import base64
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

APP_PATH = '/home/ubuntu/dod-integration'
APP = Path(APP_PATH)
KEYS = (
    'DISCORD_BOT_TOKEN', 'DISCORD_GUILD_ID', 'DISCORD_APPLICATION_ID',
    'TEAM_USER_IDS', 'APPROVER_USER_IDS', 'ENABLE_CHANNEL_HISTORY',
    'DISCORD_HISTORY_MODE', 'DISCORD_BLOCKED_CATEGORY_IDS',
    'DISCORD_BLOCKED_CHANNEL_IDS', 'DISCORD_ACTIONS_ENABLED',
    'DISCORD_APPROVAL_CHANNEL_ID', 'ATLASSIAN_SITE', 'ATLASSIAN_EMAIL',
    'ATLASSIAN_API_TOKEN', 'PUBLIC_BASE_URL', 'GITHUB_OAUTH_CLIENT_ID',
    'GITHUB_OAUTH_CLIENT_SECRET', 'MCP_ALLOWED_GITHUB_USERS',
    'DISCORD_APPROVER_ROLE_IDS', 'DATABASE_PATH', 'DOD_COMMUNITY_ENABLED',
)
CORE = (
    'DISCORD_BOT_TOKEN', 'DISCORD_GUILD_ID', 'DISCORD_APPLICATION_ID',
    'ATLASSIAN_SITE', 'ATLASSIAN_EMAIL', 'ATLASSIAN_API_TOKEN',
    'PUBLIC_BASE_URL', 'GITHUB_OAUTH_CLIENT_ID', 'GITHUB_OAUTH_CLIENT_SECRET',
    'MCP_ALLOWED_GITHUB_USERS',
)
NUMERIC = {'DISCORD_GUILD_ID', 'DISCORD_APPLICATION_ID', 'DISCORD_APPROVAL_CHANNEL_ID'}
ID_LIST = {'TEAM_USER_IDS', 'APPROVER_USER_IDS', 'DISCORD_BLOCKED_CATEGORY_IDS',
           'DISCORD_BLOCKED_CHANNEL_IDS', 'DISCORD_APPROVER_ROLE_IDS'}
SAFE_EXCEPTIONS = {'ValueError', 'TypeError', 'AttributeError', 'RuntimeError',
                   'ModuleNotFoundError', 'ImportError', 'SystemExit',
                   'discord.errors.LoginFailure',
                   'discord.errors.PrivilegedIntentsRequired'}


def parse_env(text):
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('export '):
            line = line[7:].lstrip()
        if line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        if key not in KEYS:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        found[key] = value
    return found


def key_status(key, found):
    if key not in found:
        return 'missing'
    value = found[key]
    if not value:
        return 'empty'
    if key in NUMERIC and not value.isdecimal():
        return 'invalid_numeric'
    if key in ID_LIST and not all(part.strip().isdecimal() for part in value.split(',')):
        return 'invalid_id_list'
    if key in {'ENABLE_CHANNEL_HISTORY', 'DISCORD_ACTIONS_ENABLED', 'DOD_COMMUNITY_ENABLED'} and value.lower() not in {'true', 'false'}:
        return 'invalid_boolean'
    if key == 'DISCORD_HISTORY_MODE' and value.lower() not in {'allowlist', 'all_except'}:
        return 'invalid_mode'
    if key in {'PUBLIC_BASE_URL', 'ATLASSIAN_SITE'} and not value.startswith('https://'):
        return 'invalid_https_url'
    return 'set'


def report_env(label, text):
    found = parse_env(text)
    for key in KEYS:
        print(f'{label} {key}={key_status(key, found)}')
    return all(key_status(key, found) == 'set' for key in CORE)


def read_env(path):
    try:
        return path.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return None


def run_quiet(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def service_report(service):
    result = run_quiet(['sudo', '-n', 'systemctl', 'show', service,
                        '-p', 'ActiveState', '-p', 'SubState', '-p', 'Result',
                        '-p', 'ExecMainStatus', '--no-pager'])
    if result is None or result.returncode:
        print(f'{service} status=unavailable')
        return
    for line in result.stdout.splitlines():
        key, _, value = line.partition('=')
        if key in {'ActiveState', 'SubState', 'Result'}:
            value = value if re.fullmatch(r'[a-z-]{1,32}', value) else 'unknown'
        elif key == 'ExecMainStatus':
            value = value if value.isdecimal() else 'unknown'
        else:
            continue
        print(f'{service} {key}={value}')


def journal_report(service):
    result = run_quiet(['sudo', '-n', 'journalctl', '-u', service, '-n', '400',
                        '--no-pager', '-o', 'cat'])
    if result is None or result.returncode:
        print(f'{service} journal=unavailable')
        return
    frames = []
    exceptions = []
    reasons = set()
    traceback_count = 0
    preview_failures = []
    for line in result.stdout.splitlines():
        preview = re.search(
            r'Oracle preview failure kind=(welcome|boost) '
            r'stage=(acknowledge|acknowledge_error|authorize|render|upload|error_edit|error_followup) '
            r'error=([A-Za-z_][A-Za-z0-9_]{0,63}) interaction=[0-9]{1,30}$', line)
        if preview and service == 'dod-discord':
            preview_failures.append(':'.join(preview.groups()))
        if line.startswith('Traceback (most recent call last)'):
            traceback_count += 1
            frames = []
        frame = re.search(r'^\s*File "([^"]+)", line (\d+)', line)
        if frame:
            filename = frame.group(1).rsplit('/', 1)[-1] if frame.group(1).startswith(APP_PATH + '/') else ''
            if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', filename):
                frames.append(f'{filename}:{frame.group(2)}')
        error = re.match(r'^\s*([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Failure)|SystemExit):', line)
        if error:
            exceptions.append(error.group(1) if error.group(1) in SAFE_EXCEPTIONS else 'other')
        if 'MCP is disabled until PUBLIC_BASE_URL' in line:
            reasons.add('mcp_oauth_config_missing')
        if 'Set DISCORD_BOT_TOKEN and DISCORD_GUILD_ID in .env' in line:
            reasons.add('discord_bot_token_or_guild_missing')
        if 'invalid literal for int()' in line:
            reasons.add('numeric_config_invalid')
        if 'No module named' in line:
            reasons.add('python_module_missing')
    print(f'{service} traceback_count={traceback_count}')
    print(f'{service} exception_types={",".join(dict.fromkeys(exceptions[-8:])) or "none"}')
    print(f'{service} last_traceback_frames={",".join(frames[-8:]) or "none"}')
    print(f'{service} classified_reasons={",".join(sorted(reasons)) or "none"}')
    if service == 'dod-discord':
        print(f'{service} preview_failure_count={len(preview_failures)}')
        print(f'{service} last_preview_failure={preview_failures[-1] if preview_failures else "none"}')


def artwork_report():
    for kind, filename in (('welcome', 'welcome_banner.png'), ('boost', 'boost_banner.png')):
        path = APP / 'src' / 'dod' / 'assets' / filename
        try:
            with path.open('rb') as artwork:
                signature = artwork.read(8)
            valid = signature == b'\x89PNG\r\n\x1a\n' and 8 < path.stat().st_size <= 8 * 1024 * 1024
        except OSError:
            valid = False
        print(f'deployed_artwork_{kind}={"valid_png" if valid else "missing_or_invalid"}')


def remote_report():
    current = read_env(APP / '.env')
    print(f'remote_env_file={"present" if current is not None else "missing_or_unreadable"}')
    if current is not None:
        report_env('remote_current', current)
    backups = sorted((p for p in APP.glob('.env.backup.*')
                      if re.fullmatch(r'\.env\.backup\.\d{14}', p.name)), reverse=True)
    print(f'backup_count={len(backups)}')
    for path in backups[:3]:
        text = read_env(path)
        if text is not None:
            report_env(f'backup_{path.name[-14:]}', text)
    recoverable = next((p.name for p in backups if
                        (text := read_env(p)) is not None and
                        all(key_status(key, parse_env(text)) == 'set' for key in CORE)), None)
    print(f'complete_core_backup={recoverable or "none"}')
    print(f'python_venv={"present" if (APP / ".venv/bin/python").is_file() else "missing"}')
    artwork_report()
    for service in ('dod-mcp', 'dod-discord', 'dod-ngrok'):
        service_report(service)
        journal_report(service)
    try:
        with socket.create_connection(('127.0.0.1', 8000), timeout=2):
            print('local_port_8000=listening')
    except OSError:
        print('local_port_8000=closed')


def validate_required(text):
    found = parse_env(text)
    required = list(CORE)
    if found.get('ENABLE_CHANNEL_HISTORY', '').lower() == 'true' or \
            found.get('DISCORD_ACTIONS_ENABLED', '').lower() == 'true':
        required.append('DISCORD_BLOCKED_CATEGORY_IDS')
    if found.get('DISCORD_ACTIONS_ENABLED', '').lower() == 'true':
        required.extend(('DISCORD_BLOCKED_CHANNEL_IDS', 'ENABLE_CHANNEL_HISTORY',
                         'DISCORD_HISTORY_MODE'))
    bad = [(key, key_status(key, found)) for key in dict.fromkeys(required)
           if key_status(key, found) != 'set']
    if found.get('DISCORD_ACTIONS_ENABLED', '').lower() == 'true':
        for key, expected in (('ENABLE_CHANNEL_HISTORY', 'true'),
                              ('DISCORD_HISTORY_MODE', 'all_except')):
            if found.get(key, '').lower() != expected and not any(k == key for k, _ in bad):
                bad.append((key, 'incompatible_with_actions'))
    for key, status in bad:
        print(f'::error::DOD_ENV_FILE {key}={status}')
    if not bad:
        print('DOD_ENV_FILE contains the required startup and Discord guard keys.')
    return not bad


def validate_recovery_snapshot(text):
    """Verify a DOD production snapshot before export or restoring the GitHub secret."""
    if not validate_required(text):
        return False
    found = parse_env(text)
    protected_settings = (
        'ENABLE_CHANNEL_HISTORY', 'DISCORD_ACTIONS_ENABLED', 'DISCORD_HISTORY_MODE',
        'DISCORD_BLOCKED_CATEGORY_IDS', 'DISCORD_BLOCKED_CHANNEL_IDS', 'DISCORD_APPROVAL_CHANNEL_ID',
    )
    bad = [key for key in protected_settings if key_status(key, found) != 'set']
    for key in bad:
        print(f'::error::Recovery snapshot lacks a valid {key}')
    return not bad


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_api(url, authorization):
    """Make one bounded, read-only request and report no response body or request headers."""
    request = Request(url, headers={'Accept': 'application/json'}, method='GET')
    request.add_unredirected_header('Authorization', authorization)
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            return 'http_200', json.loads(response.read(1024 * 1024))
    except HTTPError as exc:
        return f'http_{exc.code}', None
    except (OSError, ValueError):
        return 'unavailable', None


def verify_integrations(text):
    if not validate_recovery_snapshot(text):
        return False
    values = parse_env(text)
    app, guild = values['DISCORD_APPLICATION_ID'], values['DISCORD_GUILD_ID']
    discord_status, commands = read_api(
        f'https://discord.com/api/v10/applications/{app}/guilds/{guild}/commands',
        'Bot ' + values['DISCORD_BOT_TOKEN'])
    expected = {'review', 'acknowledge', 'approve', 'reject', 'approvals'}
    names = {item.get('name') for item in commands if isinstance(item, dict)} if isinstance(commands, list) else set()
    approval_commands_present = expected <= names
    print(f'discord_commands={discord_status}')
    print(f'discord_approval_commands={"present" if approval_commands_present else "unverified"}')

    site = values['ATLASSIAN_SITE'].rstrip('/')
    if site != 'https://yomalkannangara.atlassian.net':
        print('atlassian_origin=unverified')
        return False
    basic = base64.b64encode(f"{values['ATLASSIAN_EMAIL']}:{values['ATLASSIAN_API_TOKEN']}".encode()).decode()
    jira_status, project = read_api(site + '/rest/api/3/project/KAN', 'Basic ' + basic)
    confluence_status, space = read_api(site + '/wiki/api/v2/spaces/65797', 'Basic ' + basic)
    print(f'jira_project_read={jira_status}')
    print(f'confluence_space_read={confluence_status}')
    return (approval_commands_present and isinstance(project, dict) and project.get('key') == 'KAN'
            and isinstance(space, dict) and str(space.get('id')) == '65797')


if __name__ == '__main__':
    if sys.argv[1:] == ['--secret']:
        report_env('production_secret', os.environ.get('DOD_ENV_FILE', ''))
    elif sys.argv[1:] == ['--validate-required']:
        raise SystemExit(0 if validate_required(os.environ.get('DOD_ENV_FILE', '')) else 1)
    elif sys.argv[1:] == ['--remote']:
        remote_report()
    elif sys.argv[1:] == ['--validate-remote-snapshot']:
        current = read_env(APP / '.env')
        raise SystemExit(0 if current is not None and validate_recovery_snapshot(current) else 1)
    elif sys.argv[1:] == ['--verify-integrations']:
        current = read_env(APP / '.env')
        raise SystemExit(0 if current is not None and verify_integrations(current) else 1)
    else:
        raise SystemExit('Use --secret or --remote')
