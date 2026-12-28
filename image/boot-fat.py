# Copyright (c) 2026 HyprMini; MIT
"""Apply only the staged changes to the existing FAT volume with mtools."""
import filecmp
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def apply(fat, tree, factory):
    config = tree / 'config.txt'
    lines = config.read_text().splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.strip() == '[pi5]')
    end = next((i for i in range(index + 1, len(lines)) if lines[i].lstrip().startswith('[')), len(lines))
    lines[index+1:end] = ['dtparam=pciex1\n', 'disable_splash=1\n', *(
        line for line in lines[index+1:end]
        if not re.match(r'\s*(dtparam=pciex1(?:=\S*)?|disable_splash=\S+)\s*(?:#.*)?$', line)
    )]
    config.write_text(''.join(lines))
    marker = tree / 'rackhud-factory.txt'
    if factory:
        marker.write_bytes(b'')
    else:
        marker.unlink(missing_ok=True)

    cmdline = (tree / 'cmdline.txt').read_text().split()
    if 'resize' not in cmdline or 'root=PARTUUID=8c5d30bf-02' not in cmdline:
        raise RuntimeError('Pi command line lost resize or root PARTUUID')

    def run(cmd, *args):
        subprocess.run([cmd, '-i', str(fat), *map(str, args)], check=True)

    def entries(root):
        return {p.relative_to(root) for p in root.rglob('*')}

    with tempfile.TemporaryDirectory(dir='.') as tmp:
        original = Path(tmp)
        run('mcopy', '-s', '::*', original)
        before, after = entries(original), entries(tree)
        for p in sorted(before-after, key=lambda path: (-len(path.parts), path)):
            run('mrd' if (original/p).is_dir() else 'mdel', f'::/{p}')
        for p in sorted(after, key=lambda path: (len(path.parts), path)):
            item = tree/p
            if item.is_symlink():
                raise RuntimeError(f'FAT cannot store symlink {p}')
            if item.is_dir():
                if p not in before:
                    run('mmd', f'::/{p}')
            elif p not in before or not filecmp.cmp(item, original/p, shallow=False):
                run('mcopy', '-o', item, f'::/{p}')


if __name__ == '__main__':
    apply(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] == '1')
