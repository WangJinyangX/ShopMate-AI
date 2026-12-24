import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from distribution_metadata import metadata


class DistributionMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.revision = "a" * 40
        self.runtime = self.root / "runtime.tar"
        self.runtime.write_bytes(b"synthetic candidate")
        self.candidate = self.root / "candidate.json"
        self.sources = self.root / "source.tar.gz"
        digest = "sha256:" + "b" * 64
        image = dict.fromkeys(
            (
                "originalId",
                "loadedCandidateId",
                "configDigest",
                "runtimeConfigFingerprint",
            ),
            digest,
        )
        image["orderedDiffIDs"] = [digest]
        self.receipt = {
            "schema": 1,
            "revision": self.revision,
            "originalArchiveSha256": digest,
            "candidateArchiveSha256": "sha256:"
            + hashlib.sha256(self.runtime.read_bytes()).hexdigest(),
            "images": {"api": image, "web": image},
            "unlisted": "private fixture",
        }
        self.candidate.write_text(json.dumps(self.receipt))
        self.bundle()

    def bundle(self, candidate=None):
        entries = {
            "candidate.json": (
                candidate if candidate is not None else self.candidate.read_bytes()
            ),
            "manifest.json": b'{"synthetic":"raw values not included"}',
            "source.txt": b"mock source",
        }
        entries["SHA256SUMS"] = "".join(
            f"{hashlib.sha256(value).hexdigest()}  {key}\n"
            for key, value in entries.items()
        ).encode()
        with tarfile.open(self.sources, "w:gz") as archive:
            for key, value in entries.items():
                member = tarfile.TarInfo("container-sources/" + key)
                member.size = len(value)
                archive.addfile(member, io.BytesIO(value))

    def verify(self):
        return metadata(self.candidate, self.runtime, self.sources, self.revision)

    def test_only_approved_metadata_is_exposed(self):
        result = self.verify()
        self.assertIs(result["promotionAllowed"], False)
        self.assertEqual(result["verifiedSourceMembers"], 3)
        self.assertEqual(set(result["images"]), {"api", "web"})
        self.assertNotIn("private fixture", json.dumps(result))
        self.assertNotIn("raw values", json.dumps(result))

    def test_wrong_source_candidate_is_rejected(self):
        self.bundle(b"an unrelated candidate")
        with self.assertRaises(ValueError):
            self.verify()

    def test_changed_archive_is_rejected(self):
        self.runtime.write_bytes(b"another image")
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main()
