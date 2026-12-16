#!/usr/bin/env python3
"""Read-only DOD startup diagnostics. Output is an allowlist of status codes.

Never print .env contents, journal lines, exception messages, or command stderr.
"""

import os
import re
import socket
import subprocess
import sys
from pathlib import Path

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
)
CORE = (
    'DISCORD_BOT_TOKEN', 'DISCORD_GUILD_ID', 'DISCORD_APPLICATION_ID',
    'ATLASSIAN_SITE', 'ATLASSIAN_EMAIL', 'ATLASSIAN_API_TOKEN',
    'PUBLIC_BASE_URL', 'GITHUB_OAUTH_CLIENT_ID', 'GITHUB_OAUTH_CLIENT_SECRET',
    'MCP_ALLOWED_GITHUB_USERS',
)
NUMERIC = {'DISCORD_GUILD_ID', 'DISCORD_APPLICATION_ID', 'DISCORD_APPROVAL_CHANNEL_ID'}
ID_LIST = {'TEAM_USER_IDS', 'APPROVER_USER_IDS', 'DISCORD_BLOCKED_CATEGORY_IDS',
           'DISCORD_BLOCKED_CHANNEL_IDS'}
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
    if key in {'ENABLE_CHANNEL_HISTORY', 'DISCORD_ACTIONS_ENABLED'} and value.lower() not in {'true', 'false'}:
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
    for line in result.stdout.splitlines():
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


if __name__ == '__main__':
    if sys.argv[1:] == ['--secret']:
        report_env('production_secret', os.environ.get('DOD_ENV_FILE', ''))
    elif sys.argv[1:] == ['--validate-required']:
        raise SystemExit(0 if validate_required(os.environ.get('DOD_ENV_FILE', '')) else 1)
    elif sys.argv[1:] == ['--remote']:
        remote_report()
    else:
        raise SystemExit('Use --secret or --remote')
