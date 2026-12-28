# Copyright (c) 2026 HyprMini; MIT
"""Put only changed chunks of a regular root-partition file into a QCOW2."""
from pathlib import Path
import subprocess
import sys
import tempfile


def overlay(base, modified, root_offset, qcow):
    unit = 1024 * 1024
    changed = 0
    commands = []
    # 64 MiB maximum per qemu-io allocation; files are removed after writeback.
    with tempfile.TemporaryDirectory(dir='/work') as tmp, open(base, 'rb') as old, open(modified, 'rb') as new:
        old.seek(root_offset)
        start = offset = root_offset
        buffer = bytearray()

        def flush():
            if not buffer:
                return
            path = Path(tmp) / str(start)
            path.write_bytes(buffer)
            commands.append((path, start, len(buffer)))
            buffer.clear()

        for data in iter(lambda: new.read(unit), b''):
            if data == old.read(len(data)):
                flush()
            else:
                if not buffer:
                    start = offset
                buffer.extend(data)
                changed += len(data)
                if len(buffer) >= 64*unit:
                    flush()
            offset += len(data)
        flush()
        for path, start, length in commands:
            subprocess.run(['qemu-io', '-f', 'qcow2', '-c', f'write -q -s {path} {start} {length}', qcow], check=True)
    print(f'VM overlay patched {changed} bytes in {len(commands)} runs', flush=True)


if __name__ == '__main__':
    overlay(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4])
