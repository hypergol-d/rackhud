# Copyright (c) 2026 HyprMini; MIT
"""Read the two-partition Pi MBR; optionally enlarge only partition 2."""
import os
import stat
import struct
import sys


def layout(path, new_size=None):
    with open(path, 'rb' if new_size is None else 'r+b') as disk:
        st = os.fstat(disk.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError('image must be a regular file')
        mbr = disk.read(512)
        if len(mbr) != 512 or mbr[510:] != b'\x55\xaa':
            raise ValueError('expected DOS partition table')
        if [mbr[450 + 16*i] for i in range(4)] != [0x0c, 0x83, 0, 0]:
            raise ValueError('expected FAT32 followed by Linux root')
        boot, boot_n = struct.unpack_from('<II', mbr, 454)
        root, root_n = struct.unpack_from('<II', mbr, 470)
        if not (0 < boot < boot+boot_n <= root < root+root_n <= st.st_size//512):
            raise ValueError('invalid Pi image geometry')
        if new_size is not None:
            if not st.st_size < new_size < 16_000_000_000 or new_size % 512:
                raise ValueError('expected aligned growth with room on a 16 GB card')
            root_n = new_size//512 - root
            disk.truncate(new_size)
            disk.seek(474)
            disk.write(struct.pack('<I', root_n))
        return boot*512, boot_n*512, root*512, root_n*512


if __name__ == '__main__':
    print(*layout(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None))
