"""Exercise the Discord-only activation and rollback without systemd or SSH."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('dod_community_flag.sh')
DISABLED = '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=false\n'
ENABLED = '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=true\n'


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'uses a POSIX command shim')
class CommunityFlagTests(unittest.TestCase):
    def test_apply_only_restarts_discord_and_leaves_env_alone(self):
        result, commands, flag = self.run_toggle('true')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(commands, ['restart dod-discord.service'])
        self.assertEqual(flag, ENABLED)

    def test_first_sync_failure_restores_prior_override(self):
        result, commands, flag = self.run_toggle('true', previous=DISABLED, fail_first=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(commands, ['restart dod-discord.service', 'restart dod-discord.service'])
        self.assertEqual(flag, DISABLED)
        self.assertIn('Previous override restored and Discord command sync verified.', result.stdout)

    def test_invalid_flag_fails_before_any_systemd_action(self):
        result, commands, flag = self.run_toggle('yes', previous=DISABLED)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(commands, [])
        self.assertEqual(flag, DISABLED)

    def run_toggle(self, requested, previous=None, fail_first=False):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            shims = root / 'bin'
            shims.mkdir()
            shim = shims / 'sudo'
            shim.write_text('#!' + sys.executable + '\n' + FAKE_SUDO, encoding='utf-8')
            shim.chmod(0o700)
            delay = shims / 'sleep'
            delay.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            delay.chmod(0o700)
            directory = root / 'dod-discord.service.d'
            directory.mkdir()
            target = directory / '50-oracle-community.conf'
            if previous is not None:
                target.write_text(previous, encoding='utf-8')
            config = root / '.env'
            config.write_bytes(b'DISCORD_BOT_TOKEN=synthetic-credential\n')
            local_script = root / 'toggle.sh'
            local_script.write_text(SCRIPT.read_text(encoding='utf-8').replace(
                '/etc/systemd/system/dod-discord.service.d', shlex.quote(str(directory))), encoding='utf-8')
            env = {**os.environ, 'PATH': str(shims) + os.pathsep + os.environ['PATH'],
                   'DOD_TEST_ROOT': str(root), 'DOD_TEST_FAIL_FIRST': str(int(fail_first))}
            result = subprocess.run(['bash', str(local_script), requested], env=env,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(config.read_bytes(), b'DISCORD_BOT_TOKEN=synthetic-credential\n')
            events = root / 'events'
            return (result, events.read_text().splitlines() if events.exists() else [],
                    target.read_text() if target.exists() else None)


FAKE_SUDO = '''\
import os
from pathlib import Path
import subprocess
import sys

args = sys.argv[2:]
root = Path(os.environ['DOD_TEST_ROOT'])
events = root / 'events'
if args[0] not in ('systemctl', 'journalctl'):
    if args[0] not in ('test', 'cat', 'install', 'mv', 'rm'):
        raise SystemExit(2)
    raise SystemExit(subprocess.call(args))
restarts = len(events.read_text().splitlines()) if events.exists() else 0
if args[:2] == ['systemctl', 'restart']:
    with events.open('a') as out:
        out.write(' '.join(args[1:]) + '\\n')
elif args[:2] == ['systemctl', 'show']:
    print(f'{restarts:032x}')
elif args[0] == 'journalctl':
    if not (restarts == 1 and os.environ['DOD_TEST_FAIL_FIRST'] == '1'):
        print('Ready as fake-bot; synced 23 commands to guild 1234')
elif args[1] not in ('daemon-reload', 'is-active'):
    raise SystemExit(2)
'''


if __name__ == '__main__':
    unittest.main()
