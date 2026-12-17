import base64
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import x25519

import dod_env_recovery as recovery
from dod_diagnostics import CORE
from dod_read_env_snapshot import read_snapshot, snapshot_name


class RecoveryTests(unittest.TestCase):
    def test_snapshot_preserves_every_byte_without_using_corrupted_secret(self):
        values = {key: 'never-log-fake-secret' for key in CORE}
        values.update(DISCORD_GUILD_ID='123', DISCORD_APPLICATION_ID='456',
                      ATLASSIAN_SITE='https://example.invalid', PUBLIC_BASE_URL='https://example.invalid',
                      ENABLE_CHANNEL_HISTORY='true', DISCORD_ACTIONS_ENABLED='true',
                      DISCORD_HISTORY_MODE='all_except', DISCORD_BLOCKED_CATEGORY_IDS='789',
                      DISCORD_BLOCKED_CHANNEL_IDS='987', DISCORD_APPROVAL_CHANNEL_ID='654',
                      DISCORD_APPROVER_ROLE_IDS='890', DATABASE_PATH='"./custom storage/queue.sqlite3"')
        original = ('# Preserve quoting, comments and CRLF\r\n'
                    + '\r\n'.join(f'{key}={value}' for key, value in values.items())).encode()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(recovery.checked_snapshot(original), original)
        self.assertNotIn('never-log-fake-secret', output.getvalue())
        self.assertNotIn('custom storage', output.getvalue())

    def test_snapshot_selector_only_allows_fixed_filenames(self):
        self.assertEqual(snapshot_name('current'), '.env')
        self.assertEqual(snapshot_name('20261217054805'), '.env.backup.20261217054805')
        for invalid in ('../.env', '.env', 'current; echo x', '20261217054805 extra'):
            with self.assertRaises(ValueError):
                snapshot_name(invalid)

    @unittest.skipUnless(os.name == 'posix', 'Oracle snapshot opening uses Linux directory descriptors')
    def test_snapshot_read_rejects_symlinks_and_nonregular_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '.env').write_bytes(b'fake')
            self.assertEqual(read_snapshot('current', temp), b'fake')
            (root / '.env.backup.20261217054805').symlink_to(root / '.env')
            with self.assertRaises(OSError):
                read_snapshot('20261217054805', temp)
            os.mkfifo(root / '.env.backup.20261217054806')
            with self.assertRaises(ValueError):
                read_snapshot('20261217054806', temp)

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

    def test_incomplete_snapshot_is_rejected(self):
        with self.assertRaises(ValueError), contextlib.redirect_stdout(io.StringIO()):
            recovery.checked_snapshot(b'DOD_COMMUNITY_ENABLED=true')


if __name__ == '__main__':
    unittest.main()
