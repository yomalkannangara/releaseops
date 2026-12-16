import base64
import contextlib
import io
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import x25519
from dotenv import dotenv_values

import dod_env_recovery as recovery
from dod_diagnostics import CORE


class RecoveryTests(unittest.TestCase):
    def test_merge_preserves_credentials_and_overlays_discord_guards(self):
        values = {key: 'legacy-secret' for key in CORE}
        values.update(DISCORD_GUILD_ID='123', DISCORD_APPLICATION_ID='456',
                      ATLASSIAN_SITE='https://example.invalid',
                      PUBLIC_BASE_URL='https://example.invalid')
        backup = '\n'.join(f'{key}={value}' for key, value in values.items())
        backup += '\nDISCORD_HISTORY_MODE=allowlist\n'
        current = ('ENABLE_CHANNEL_HISTORY=true\nDISCORD_HISTORY_MODE=all_except\n'
                   'DISCORD_ACTIONS_ENABLED=true\nDISCORD_BLOCKED_CATEGORY_IDS=789\n'
                   'DISCORD_BLOCKED_CHANNEL_IDS=987\nDISCORD_APPROVAL_CHANNEL_ID=654\n')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            merged = recovery.merge_env(backup, current)
        parsed = dotenv_values(stream=io.StringIO(merged.decode('utf-8')))
        self.assertEqual(parsed['DISCORD_BOT_TOKEN'], 'legacy-secret')
        self.assertEqual(parsed['DISCORD_HISTORY_MODE'], 'all_except')
        self.assertEqual(parsed['DISCORD_BLOCKED_CATEGORY_IDS'], '789')
        self.assertNotIn('legacy-secret', output.getvalue())

    def test_encryption_round_trip_and_tamper_rejection(self):
        private = x25519.X25519PrivateKey.generate()
        private_bytes = private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption())
        public_bytes = private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
        blob = recovery.encrypt(b'do-not-print-this', base64.b64encode(public_bytes))
        self.assertNotIn(b'do-not-print-this', blob)
        self.assertEqual(recovery.decrypt(blob, base64.b64encode(private_bytes)), b'do-not-print-this')
        with self.assertRaises(Exception):
            recovery.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), base64.b64encode(private_bytes))

    def test_incomplete_backup_is_rejected(self):
        with self.assertRaises(ValueError):
            recovery.merge_env('DISCORD_BOT_TOKEN=old\n',
                               'ENABLE_CHANNEL_HISTORY=true\nDISCORD_HISTORY_MODE=all_except\n')


if __name__ == '__main__':
    unittest.main()
