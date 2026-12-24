import hashlib
import io
import json
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import sharp_source_archive as source


class SharpSourceArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "official.tar.xz"
        self.tree = self.root / "tree.json"
        self.git_tree = "a" * 40
        blobs = []
        with tarfile.open(self.archive, "w:xz") as tar:
            for name, data, mode in (
                ("COPYING", b"synthetic original license", 0o644),
                ("src/build.sh", b"synthetic source", 0o755),
            ):
                member = tarfile.TarInfo("harfbuzz-14.5.0/" + name)
                member.size = len(data)
                member.mode = mode
                tar.addfile(member, io.BytesIO(data))
                blobs.append(
                    {
                        "type": "blob",
                        "path": name,
                        "mode": "100755" if mode & 0o111 else "100644",
                        "sha": hashlib.sha1(
                            f"blob {len(data)}\0".encode() + data
                        ).hexdigest(),
                    }
                )
        self.tree_data = {"sha": self.git_tree, "truncated": False, "tree": blobs}
        self.tree.write_text(json.dumps(self.tree_data))
        patcher = patch.multiple(
            source,
            RELEASE_BYTES=self.archive.stat().st_size,
            RELEASE_SHA256=hashlib.sha256(self.archive.read_bytes()).hexdigest(),
            TAG_TREE=self.git_tree,
            BLOB_COUNT=2,
            LICENSE_PATHS={"COPYING"},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_other_source_keeps_original_download(self):
        callback = Mock(return_value={"url": "https://example.invalid/source.tar.gz"})
        target = self.root / "other.tar.gz"
        self.assertEqual(
            source.download_sharp_source(
                "https://example.invalid/source.tar.gz", target, callback
            ),
            callback.return_value,
        )
        callback.assert_called_once_with(
            "https://example.invalid/source.tar.gz", target
        )

    def test_explicit_equivalent_source_does_not_impersonate_tar_gz(self):
        def download(url, target):
            actual = self.archive if url == source.RELEASE else self.tree
            shutil.copyfile(actual, target)
            return {
                "url": url,
                "file": target.name,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            }

        result = source.download_sharp_source(
            source.ORIGINAL, self.root / "21-14.5.0.tar.gz", download
        )
        self.assertEqual(result["url"], source.RELEASE)
        self.assertEqual(result["requestedBuildSourceUrl"], source.ORIGINAL)
        self.assertEqual(result["file"], "21-harfbuzz-14.5.0.tar.xz")
        self.assertFalse((self.root / "21-14.5.0.tar.gz").exists())
        proof = result["equivalentOfficialSource"]
        self.assertEqual(proof["verifiedGitBlobs"], 2)
        self.assertIs(proof["originalArchiveByteIdentity"], False)

    def test_rejects_release_digest_or_git_content_or_mode_mismatch(self):
        self.assertEqual(source.verify_equivalence(self.archive, self.tree), 2)
        with patch.object(source, "RELEASE_SHA256", "0" * 64):
            with self.assertRaises(ValueError):
                source.verify_equivalence(self.archive, self.tree)
        for mutation in (
            lambda v: v["tree"][1].update(sha="0" * 40),
            lambda v: v["tree"][1].update(mode="100644"),
            lambda v: v.update(truncated=True),
            lambda v: v["tree"].pop(0),
        ):
            data = json.loads(json.dumps(self.tree_data))
            mutation(data)
            self.tree.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                source.verify_equivalence(self.archive, self.tree)


if __name__ == "__main__":
    unittest.main()
