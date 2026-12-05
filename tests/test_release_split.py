from pathlib import Path
import json, tempfile, unittest, zipfile, hashlib
from scripts.split_release import split_archive

class SplitReleaseTests(unittest.TestCase):
    def test_parts_reassemble_identically_and_manifest_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); archive=root/'CellGemma-Desktop-v1.2.0-Windows-x64-App.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('CellGemma Desktop/CellGemma Desktop.exe',b'clearly-labelled-unit-fixture'*10)
            m=split_archive(archive,root/'parts','1.2.0','app',part_bytes=128)
            joined=b''.join((root/'parts'/p['name']).read_bytes() for p in m['parts'])
            self.assertEqual(joined,archive.read_bytes())
            self.assertEqual(hashlib.sha256(joined).hexdigest(),m['archive']['sha256'])
            self.assertTrue(all(p['bytes']<=128 for p in m['parts']))
            self.assertTrue(all(p['url'].startswith('https://github.com/jerryyao46-ux/cellgemma-desktop/releases/download/v1.2.0/') for p in m['parts']))
    def test_invalid_size_and_archive_name_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with self.assertRaises(ValueError):split_archive(root/'a.zip',root/'parts','1.2.0','app',part_bytes=2*1024**3)
            with self.assertRaises(ValueError):split_archive(root/'a.zip',root/'parts','1.2.0','app')
    def test_archive_missing_desktop_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); archive=root/'CellGemma-Desktop-v1.2.0-Windows-x64-App.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('../escaped.txt','bad')
            with self.assertRaises(ValueError):split_archive(archive,root/'parts','1.2.0','app')

if __name__=='__main__':unittest.main()
