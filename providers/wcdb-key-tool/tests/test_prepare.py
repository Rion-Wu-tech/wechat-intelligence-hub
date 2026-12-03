import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("prepare_wcdb_candidate", ROOT / "prepare_candidate.py")
prepare_candidate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare_candidate)


class WcdbKeyToolPreparationTests(unittest.TestCase):
    def make_tar(self, entries):
        handle = tempfile.NamedTemporaryFile(suffix=".tar", delete=False)
        path = Path(handle.name)
        handle.close()
        with tarfile.open(path, "w") as bundle:
            for name, kind, payload in entries:
                info = tarfile.TarInfo(name)
                info.type = kind
                if kind == tarfile.REGTYPE:
                    info.size = len(payload)
                    bundle.addfile(info, io.BytesIO(payload))
                else:
                    info.linkname = payload
                    bundle.addfile(info)
        return path

    def test_patch_matches_pinned_manifest(self):
        manifest = json.loads((ROOT / "candidate.json").read_text(encoding="utf-8"))
        patch_path = ROOT / manifest["patch"]
        self.assertEqual(hashlib.sha256(patch_path.read_bytes()).hexdigest(), manifest["patch_sha256"])
        self.assertEqual(manifest["status"], "candidate_not_default")
        self.assertFalse(manifest["fresh_wechat_acquisition_verified"])
        self.assertTrue((ROOT / "LICENSE.upstream").is_file())

    def test_reject_unsafe_archive_entries(self):
        for entries in (
            [("../escape", tarfile.REGTYPE, b"x")],
            [("/abs", tarfile.REGTYPE, b"x")],
            [(".git/config", tarfile.REGTYPE, b"x")],
            [("link", tarfile.SYMTYPE, "target")],
        ):
            archive = self.make_tar(entries)
            try:
                with tempfile.TemporaryDirectory() as directory:
                    with self.assertRaises(ValueError):
                        prepare_candidate.unpack(archive, Path(directory))
            finally:
                archive.unlink()

    def test_regular_file_extracts_without_overwrite(self):
        archive = self.make_tar([("wcdb_key_tool_windows.py", tarfile.REGTYPE, b"ok\n")])
        try:
            with tempfile.TemporaryDirectory() as directory:
                destination = Path(directory)
                prepare_candidate.unpack(archive, destination)
                self.assertEqual((destination / "wcdb_key_tool_windows.py").read_text(encoding="utf-8"), "ok\n")
                with self.assertRaises(FileExistsError):
                    prepare_candidate.unpack(archive, destination)
        finally:
            archive.unlink()


if __name__ == "__main__":
    unittest.main()
