# Copyright (c) 2026 HyprMini; MIT
import os
from pathlib import Path
import struct
import tempfile
import unittest

import fidelity
from partitions import layout


class ImageTests(unittest.TestCase):
    def test_growth_preserves_mbr_except_root_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'disk.img'
            mbr = bytearray(512)
            mbr[440:444] = bytes.fromhex('bf305d8c')
            mbr[450] = 0x0c
            mbr[466] = 0x83
            struct.pack_into('<II', mbr, 454, 1, 4)
            struct.pack_into('<II', mbr, 470, 5, 27)
            mbr[510:] = b'\x55\xaa'
            with path.open('wb') as f:
                f.write(mbr)
                f.truncate(32*512)
            self.assertEqual(layout(path), (512, 2048, 2560, 13824))
            self.assertEqual(layout(path, 64*512), (512, 2048, 2560, 30208))
            data = path.read_bytes()
            self.assertEqual(len(data), 64*512)
            self.assertEqual(data[:474], mbr[:474])
            self.assertEqual(data[478:512], mbr[478:])

    def test_fidelity_fails_when_unchanged_file_loses_setuid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before, after = root/'before', root/'after'
            for d in before, after:
                d.mkdir()
                (d/'file').write_bytes(b'identical')
            (before/'file').chmod(0o4755)
            (after/'file').chmod(0o755)
            with self.assertRaises(SystemExit):
                fidelity.check(before, after, root/'fidelity.tsv')
            self.assertIn('unexpected_metadata\t"file"', (root/'fidelity.tsv').read_text())

    def test_fidelity_records_changed_symlink_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before, after = root/'before', root/'after'
            for d, dest in ((before, 'old'), (after, 'new')):
                d.mkdir()
                os.symlink(dest, d/'link')
            fidelity.check(before, after, root/'fidelity.tsv')
            self.assertIn('replaced_type_or_link_target\t"link"', (root/'fidelity.tsv').read_text())


if __name__ == '__main__':
    unittest.main()
