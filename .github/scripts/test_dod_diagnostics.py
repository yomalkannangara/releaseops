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


if __name__ == '__main__':
    unittest.main()
