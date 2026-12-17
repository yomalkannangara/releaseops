"""Exercise the Discord-only activation and rollback without systemd or SSH."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('dod_community_flag.sh')
DISABLED = '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=false\n'
ENABLED = '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=true\n'
BASH = os.environ.get('DOD_TEST_BASH') or (shutil.which('bash') if os.name == 'posix' else None)


@unittest.skipUnless(BASH, 'uses a Bash command shim')
class CommunityFlagTests(unittest.TestCase):
    def test_apply_only_restarts_discord_and_leaves_env_alone(self):
        result, commands, flag = self.run_toggle('true')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(commands, ['restart dod-discord.service'])
        self.assertEqual(flag, ENABLED)

    def test_first_sync_failure_restores_prior_override(self):
        result, commands, flag = self.run_toggle('true', previous=DISABLED, fail_first=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(commands, ['restart dod-discord.service', 'restart dod-discord.service'],
                         result.stdout + result.stderr)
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
            shim.write_bytes(FAKE_SUDO.encode())
            shim.chmod(0o700)
            delay = shims / 'sleep'
            delay.write_bytes(b'#!/bin/sh\nexit 0\n')
            delay.chmod(0o700)
            directory = root / 'dod-discord.service.d'
            directory.mkdir()
            target = directory / '50-oracle-community.conf'
            if previous is not None:
                target.write_bytes(previous.encode())
            config = root / '.env'
            config.write_bytes(b'DISCORD_BOT_TOKEN=synthetic-credential\n')
            local_script = root / 'toggle.sh'
            contents = SCRIPT.read_text(encoding='utf-8').replace(
                '/etc/systemd/system/dod-discord.service.d', shlex.quote(directory.as_posix()))
            local_script.write_bytes(contents.encode())
            env = {**os.environ, 'DOD_TEST_BIN': shims.as_posix(), 'DOD_TEST_ROOT': root.as_posix(),
                   'DOD_TEST_FAIL_FIRST': str(int(fail_first))}
            result = subprocess.run([BASH, '-c', 'PATH="$(cd "$DOD_TEST_BIN" && pwd):$PATH"; export PATH; exec bash "$@"',
                                     'test', local_script.as_posix(), requested], env=env,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(config.read_bytes(), b'DISCORD_BOT_TOKEN=synthetic-credential\n')
            events = root / 'events'
            return (result, events.read_text().splitlines() if events.exists() else [],
                    target.read_text() if target.exists() else None)


FAKE_SUDO = r'''#!/bin/bash
shift
events="$DOD_TEST_ROOT/events"
restarts=0
if [ -f "$events" ]; then restarts="$(wc -l < "$events")"; fi
case "$1" in
    test|cat|install|mv|rm) command "$@" ;;
    systemctl)
        case "$2" in
            restart) printf 'restart %s\n' "$3" >> "$events" ;;
            show) printf '%032x\n' "$restarts" ;;
            daemon-reload|is-active) exit 0 ;;
            *) exit 2 ;;
        esac ;;
    journalctl)
        if [ "$restarts" -ne 1 ] || [ "$DOD_TEST_FAIL_FIRST" -ne 1 ]; then
            echo 'Ready as fake-bot; synced 23 commands to guild 1234'
        fi ;;
    *) exit 2 ;;
esac
'''


if __name__ == '__main__':
    unittest.main()
