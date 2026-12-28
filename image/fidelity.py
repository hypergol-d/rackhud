# Copyright (c) 2026 HyprMini; MIT
"""Compare real, read-only ext4 mounts without assuming a file list."""
import errno
import filecmp
import json
import os
from pathlib import Path
import stat
import sys


def paths(root):
    stack = [Path('.')]
    while stack:
        rel = stack.pop()
        with os.scandir(root / rel) as entries:
            for entry in entries:
                child = rel / entry.name
                yield child
                if entry.is_dir(follow_symlinks=False):
                    stack.append(child)


def attribute(path, key):
    try:
        return os.getxattr(path, key, follow_symlinks=False).hex()
    except OSError as e:
        if e.errno != errno.ENOTSUP:
            raise
        return 'unreadable'  # fuse2fs lists POSIX ACLs but can't return them: only presence is compared


def metadata(path, st):
    attrs = tuple(sorted((key, attribute(path, key)) for key in os.listxattr(path, follow_symlinks=False)))
    return st.st_uid, st.st_gid, st.st_mode, attrs, st.st_rdev


def check(before, after, report):
    old_paths, new_paths = set(paths(before)), set(paths(after))
    unchanged = changed = errors = 0
    with report.open('w') as out:
        def row(kind, path, detail=''):
            print(kind, json.dumps(str(path)), detail, sep='\t', file=out)

        for p in sorted(old_paths-new_paths):
            row('removed', p)
        for p in sorted(new_paths-old_paths):
            row('added', p)
        for p in sorted(old_paths & new_paths):
            a, b = before/p, after/p
            aa, bb = a.lstat(), b.lstat()
            am, bm = metadata(a, aa), metadata(b, bb)
            kind = stat.S_IFMT(aa.st_mode)
            target_changed = kind == stat.S_IFLNK and bb.st_ino and stat.S_ISLNK(bb.st_mode) and os.readlink(a) != os.readlink(b)
            if kind != stat.S_IFMT(bb.st_mode) or target_changed:
                changed += 1
                row('replaced_type_or_link_target', p)
                continue
            links_differ = kind != stat.S_IFDIR and aa.st_nlink != bb.st_nlink
            clash = am != bm or links_differ
            # For identical inode metadata, a changed regular payload is normally
            # signaled by size or mtime. If metadata differs, compare actual bytes.
            content_changed = kind == stat.S_IFREG and (
                aa.st_size != bb.st_size or (
                    (clash or aa.st_mtime_ns != bb.st_mtime_ns) and not filecmp.cmp(a, b, shallow=False)
                )
            )
            if clash and not content_changed:
                errors += 1
                detail = f'{am}/{aa.st_nlink} -> {bm}/{bb.st_nlink}'
                row('unexpected_metadata', p, detail)
                print(f'Unexpected metadata: {p}: {detail}', file=sys.stderr)
            elif content_changed:
                changed += 1
                row('changed_payload', p, 'with metadata changes' if clash else '')
            else:
                unchanged += 1
        summary = (f'old={len(old_paths)} new={len(new_paths)} unchanged={unchanged} '
                   f'changed={changed} added={len(new_paths-old_paths)} removed={len(old_paths-new_paths)} '
                   f'unexpected_metadata={errors}')
        row('summary', '.', summary)
        print(summary, flush=True)
    if errors:
        raise SystemExit('Untouched entry metadata changed; see fidelity report')


if __name__ == '__main__':
    check(*map(Path, sys.argv[1:]))
