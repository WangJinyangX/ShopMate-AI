import hashlib
import io
import tarfile
import tempfile
from pathlib import Path
import unittest
from seal_stage_evidence import verify_archive


class SealProof(unittest.TestCase):
    def test_reopening_original_archive_rejects_tampering_or_missing_report(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "original.gz"
            value = b"raw private report"
            info = tarfile.TarInfo("scan/actual.json")
            info.size = len(value)
            with tarfile.open(p, "w:gz") as tf:
                tf.addfile(info, io.BytesIO(value))
            actual = {"sha256": hashlib.sha256(value).hexdigest(), "bytes": len(value)}
            verify_archive(p, {"privateFiles": {"scan/actual.json": actual}})
            for changed in (
                {},
                {"scan/actual.json": dict(actual, sha256="0" * 64)},
                {"scan/actual.json": actual, "build.json": actual},
            ):
                with self.assertRaises(ValueError):
                    verify_archive(p, {"privateFiles": changed})

    def test_candidate_receipt_uses_the_same_graph_not_a_rebuild(self):
        from build_stages import runtime_binding
        import copy

        final = {
            "configDigest": "config",
            "orderedDiffIDs": ["layer"],
            "descriptorRoot": "root",
        }
        graph = {
            "revision": "fixed",
            "services": {role: {"final": final} for role in ("api", "web", "edge")},
        }
        candidate = {
            "revision": "fixed",
            "candidateArchiveSha256": "bundle",
            "images": {
                role: {"configDigest": "config", "orderedDiffIDs": ["layer"]}
                for role in ("api", "web")
            },
        }
        self.assertFalse(runtime_binding(graph, candidate)["promotionAllowed"])
        stale = copy.deepcopy(candidate)
        stale["images"]["api"]["configDigest"] = "older config"
        with self.assertRaises(ValueError):
            runtime_binding(graph, stale)
