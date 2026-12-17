#!/usr/bin/env python3
"""Read Oracle's current environment or one timestamped backup over pinned SSH."""
import os
import re
import stat
import sys

APP = '/home/ubuntu/dod-integration'
MAX_BYTES = 48 * 1024


def snapshot_name(selector):
    if selector == 'current':
        return '.env'
    if re.fullmatch(r'[0-9]{14}', selector):
        return f'.env.backup.{selector}'
    raise ValueError('invalid_snapshot_selector')


def read_snapshot(selector, app=APP):
    name = snapshot_name(selector)
    dir_fd = os.open(app, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
                raise ValueError('unsafe_snapshot_file')
            data = source.read(MAX_BYTES + 1)
            if not data or len(data) > MAX_BYTES:
                raise ValueError('invalid_snapshot_size')
            return data
    finally:
        os.close(dir_fd)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('snapshot_selector_required')
        # stdout must be piped to the encryption process; never log or tee this stream.
        sys.stdout.buffer.write(read_snapshot(sys.argv[1]))
    except (OSError, ValueError):
        print('Oracle snapshot could not be read safely.', file=sys.stderr)
        raise SystemExit(1) from None
