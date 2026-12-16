#!/usr/bin/env python3
"""Encrypt a complete DOD env backup for local, secret-safe restoration.

The workflow emits only ciphertext. The local restore sends plaintext directly
to `gh secret set` on stdin; neither path prints or writes plaintext logs.
"""

import argparse
import base64
import os
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from dod_diagnostics import CORE, key_status, parse_env, validate_required

MAGIC = b'DODENV1'
AAD = b'dod-env-recovery-v1'
OVERLAY_KEYS = (
    'ENABLE_CHANNEL_HISTORY', 'DISCORD_HISTORY_MODE',
    'DISCORD_ACTIONS_ENABLED', 'DISCORD_BLOCKED_CATEGORY_IDS',
    'DISCORD_BLOCKED_CHANNEL_IDS', 'DISCORD_APPROVAL_CHANNEL_ID',
)


def raw_settings(text):
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('export '):
            line = line[7:].lstrip()
        if line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        if key.strip() in OVERLAY_KEYS:
            found[key.strip()] = value
    return found


def merge_env(backup, current_secret):
    original = parse_env(backup)
    if not all(key_status(key, original) == 'set' for key in CORE):
        raise ValueError('backup_missing_core_keys')
    overlay = raw_settings(current_secret)
    for key in OVERLAY_KEYS[:-1]:
        if not overlay.get(key, '').strip():
            raise ValueError('current_secret_missing_guard_keys')
    merged = backup.rstrip('\n') + '\n' + '\n'.join(
        f'{key}={overlay[key]}' for key in OVERLAY_KEYS if key in overlay) + '\n'
    if not validate_required(merged):
        raise ValueError('merged_env_invalid')
    return merged.encode('utf-8')


def derive_key(shared):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=AAD).derive(shared)


def encrypt(plaintext, public_key_b64):
    public = x25519.X25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64, validate=True))
    ephemeral = x25519.X25519PrivateKey.generate()
    public_bytes = ephemeral.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    nonce = os.urandom(12)
    key = derive_key(ephemeral.exchange(public))
    return MAGIC + public_bytes + nonce + AESGCM(key).encrypt(nonce, plaintext, AAD)


def decrypt(blob, private_key_b64):
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 32 + 12 + 16:
        raise ValueError('invalid_recovery_artifact')
    private = x25519.X25519PrivateKey.from_private_bytes(base64.b64decode(private_key_b64, validate=True))
    offset = len(MAGIC)
    ephemeral = x25519.X25519PublicKey.from_public_bytes(blob[offset:offset + 32])
    nonce = blob[offset + 32:offset + 44]
    return AESGCM(derive_key(private.exchange(ephemeral))).decrypt(nonce, blob[offset + 44:], AAD)


def write_exclusive(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write(data)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='action', required=True)
    generate = sub.add_parser('generate-key')
    generate.add_argument('--private-key', required=True)
    export = sub.add_parser('encrypt')
    export.add_argument('--recipient-public-key', required=True)
    export.add_argument('--output', required=True)
    restore = sub.add_parser('restore-secret')
    restore.add_argument('--private-key', required=True)
    restore.add_argument('--artifact', required=True)
    restore.add_argument('--gh', required=True)
    args = parser.parse_args()

    if args.action == 'generate-key':
        private = x25519.X25519PrivateKey.generate()
        private_bytes = private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption())
        write_exclusive(args.private_key, base64.b64encode(private_bytes))
        public_bytes = private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
        print(base64.b64encode(public_bytes).decode('ascii'))
    elif args.action == 'encrypt':
        backup = sys.stdin.buffer.read().decode('utf-8')
        merged = merge_env(backup, os.environ.get('DOD_ENV_FILE', ''))
        write_exclusive(args.output, encrypt(merged, args.recipient_public_key))
        print('Encrypted recovery artifact created; no plaintext artifact was saved.')
    else:
        private_key = Path(args.private_key).read_text(encoding='ascii').strip()
        plaintext = decrypt(Path(args.artifact).read_bytes(), private_key)
        if not validate_required(plaintext.decode('utf-8')):
            raise ValueError('decrypted_env_invalid')
        result = subprocess.run(
            [args.gh, 'secret', 'set', 'DOD_ENV_FILE', '--env', 'production',
             '--repo', 'yomalkannangara/releaseops'],
            input=plaintext, capture_output=True, timeout=30, check=False)
        if result.returncode:
            raise RuntimeError('github_secret_update_failed')
        print('Production DOD_ENV_FILE updated; no deployment was started.')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # An exception may contain secret text. Never let Python print it.
        print('Recovery operation failed; no secret values were printed.', file=sys.stderr)
        raise SystemExit(1) from None
