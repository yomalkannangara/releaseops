import contextlib
import io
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

    def test_incomplete_production_secret_fails_before_upload(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertFalse(diagnostic.validate_required(
                'ENABLE_CHANNEL_HISTORY=true\nDISCORD_ACTIONS_ENABLED=true\n'
                'DISCORD_HISTORY_MODE=all_except\n'
                'DISCORD_BLOCKED_CATEGORY_IDS=123\nDISCORD_BLOCKED_CHANNEL_IDS=456\n'))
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


if __name__ == '__main__':
    unittest.main()
