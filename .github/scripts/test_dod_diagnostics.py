import contextlib
import io
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import dod_diagnostics as diagnostic


class DiagnosticOutputTests(unittest.TestCase):
    def test_env_report_prints_status_without_values(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            diagnostic.report_env('test',
                                  'DISCORD_BOT_TOKEN=do-not-print-this\n'
                                  'PUBLIC_BASE_URL=https://do-not-print-this.example\n'
                                  'DISCORD_GUILD_ID=not-a-number\n')
        result = output.getvalue()
        self.assertIn('test DISCORD_BOT_TOKEN=set', result)
        self.assertIn('test DISCORD_GUILD_ID=invalid_numeric', result)
        self.assertNotIn('do-not-print-this', result)

    def test_journal_report_only_emits_allowlisted_diagnostics(self):
        lines = ('Traceback (most recent call last):\n'
                 '  File "/home/ubuntu/dod-integration/src/dod/config.py", line 21, in <module>\n'
                 'FakeSecretError: do-not-print-this\n'
                 'ValueError: invalid literal for int() with base 10: do-not-print-this\n')
        output = io.StringIO()
        with patch.object(diagnostic, 'run_quiet', return_value=types.SimpleNamespace(returncode=0, stdout=lines)):
            with contextlib.redirect_stdout(output):
                diagnostic.journal_report('dod-mcp')
        result = output.getvalue()
        self.assertIn('config.py:21', result)
        self.assertIn('numeric_config_invalid', result)
        self.assertIn('exception_types=other,ValueError', result)
        self.assertNotIn('do-not-print-this', result)
        self.assertNotIn('FakeSecretError', result)

    def test_preview_failure_summary_omits_private_exception_text(self):
        lines = ('WARNING Oracle preview failure kind=welcome stage=render error=TypeError '
                 'interaction=123\n'
                 'WARNING Oracle preview failure kind=boost stage=upload error=HTTPException '
                 'interaction=456\n'
                 'WARNING Oracle preview failure kind=boost stage=upload error=HTTPException '
                 'interaction=456 private-do-not-print\n')
        output = io.StringIO()
        with patch.object(diagnostic, 'run_quiet', return_value=types.SimpleNamespace(returncode=0, stdout=lines)):
            with contextlib.redirect_stdout(output):
                diagnostic.journal_report('dod-discord')
        result = output.getvalue()
        self.assertIn('preview_failure_count=2', result)
        self.assertIn('last_preview_failure=boost:upload:HTTPException', result)
        self.assertNotIn('private-do-not-print', result)
        self.assertNotIn('interaction=456', result)

    def test_artwork_report_checks_runtime_paths_without_printing_file_content(self):
        with tempfile.TemporaryDirectory() as temp:
            images = Path(temp) / 'src' / 'dod' / 'assets'
            images.mkdir(parents=True)
            (images / 'welcome_banner.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'not-public')
            output = io.StringIO()
            with patch.object(diagnostic, 'APP', Path(temp)), contextlib.redirect_stdout(output):
                diagnostic.artwork_report()
        self.assertIn('deployed_artwork_welcome=valid_png', output.getvalue())
        self.assertIn('deployed_artwork_boost=missing_or_invalid', output.getvalue())
        self.assertNotIn('not-public', output.getvalue())

    def test_incomplete_production_secret_fails_before_upload(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertFalse(diagnostic.validate_required('DOD_COMMUNITY_ENABLED=true\n'))
        result = output.getvalue()
        self.assertIn('DOD_ENV_FILE DISCORD_BOT_TOKEN=missing', result)
        self.assertNotIn('123', result)
        self.assertNotIn('456', result)

    def test_complete_production_secret_passes_without_printing_values(self):
        values = {key: 'fake-secret-value' for key in diagnostic.CORE}
        values.update(DISCORD_GUILD_ID='123', DISCORD_APPLICATION_ID='456',
                      ATLASSIAN_SITE='https://example.invalid',
                      PUBLIC_BASE_URL='https://example.invalid',
                      ENABLE_CHANNEL_HISTORY='true', DISCORD_ACTIONS_ENABLED='true',
                      DISCORD_HISTORY_MODE='all_except',
                      DISCORD_BLOCKED_CATEGORY_IDS='789',
                      DISCORD_BLOCKED_CHANNEL_IDS='987')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertTrue(diagnostic.validate_required(
                '\n'.join(f'{key}={value}' for key, value in values.items())))
        self.assertNotIn('fake-secret-value', output.getvalue())

    def test_read_only_integrations_report_does_not_print_api_bodies(self):
        values = {key: 'hidden-credential' for key in diagnostic.CORE}
        values.update(DISCORD_GUILD_ID='123', DISCORD_APPLICATION_ID='456',
                      ATLASSIAN_SITE='https://yomalkannangara.atlassian.net',
                      PUBLIC_BASE_URL='https://example.invalid',
                      ENABLE_CHANNEL_HISTORY='true', DISCORD_ACTIONS_ENABLED='true',
                      DISCORD_HISTORY_MODE='all_except', DISCORD_BLOCKED_CATEGORY_IDS='789',
                      DISCORD_BLOCKED_CHANNEL_IDS='987', DISCORD_APPROVAL_CHANNEL_ID='654')
        commands = [{'name': name} for name in ('review', 'acknowledge', 'approve', 'reject', 'approvals')]
        responses = [('http_200', commands), ('http_200', {'key': 'KAN', 'name': 'hidden-name'}),
                     ('http_200', {'id': '65797'})]
        output = io.StringIO()
        with patch.object(diagnostic, 'read_api', side_effect=responses) as read_api, contextlib.redirect_stdout(output):
            self.assertTrue(diagnostic.verify_integrations('\n'.join(f'{k}={v}' for k, v in values.items())))
        self.assertEqual(read_api.call_count, 3)
        self.assertIn('discord_approval_commands=present', output.getvalue())
        self.assertNotIn('hidden-', output.getvalue())


if __name__ == '__main__':
    unittest.main()
