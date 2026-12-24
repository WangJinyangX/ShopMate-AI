import copy
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import promotion_manifest as promotion


class ReviewedPromotionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.version = "v0.0.1"
        self.sha = "a" * 40
        self.digest = "sha256:" + "b" * 64
        self.manifest = {
            "schema": 1,
            "repository": promotion.REPO,
            "version": self.version,
            "sourceRevision": self.sha,
            "sourceTree": "c" * 40,
            "validationRun": 12,
            "codeqlRun": 13,
            "review": {
                "sourceComplete": True,
                "actualCandidateVerified": True,
                "independentReview": True,
                "businessVerified": True,
                "aiVerified": True,
                "recoveryVerified": True,
                "acceptanceReceiptSha256": "d" * 64,
            },
            "artifacts": {
                key: {"name": name, "bytes": 1, "sha256": "e" * 64}
                for key, name in promotion.names(self.version).items()
            },
            "candidateArchiveSha256": self.digest,
            "candidateArchiveBytes": 1,
            "images": {
                key: {
                    "configDigest": self.digest,
                    "runtimeConfigFingerprint": self.digest,
                    "orderedDiffIDs": [self.digest],
                }
                for key in promotion.SERVICES
            },
        }

    def test_workflow_is_manual_and_separates_publish_permission(self):
        workflow = (
            promotion.ROOT / ".github" / "workflows" / "promote-reviewed-release.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("needs: preflight", workflow)
        self.assertEqual(workflow.count("packages: write"), 1)
        self.assertEqual(workflow.count("persist-credentials: false"), 2)
        for forbidden in (
            "pull_request_target:",
            "workflow_run:",
            "gh run download",
            "actions/download-artifact",
            "contents: write",
            "docker build",
        ):
            self.assertNotIn(forbidden, workflow)

    def test_manifest_rejects_unreviewed_or_arbitrary_inputs(self):
        self.assertEqual(promotion.validate(self.manifest, self.version), self.manifest)
        for mutation in (
            lambda d: d.update(url="https://example.invalid"),
            lambda d: d.update(schema=True),
            lambda d: d.update(validationRun=True),
            lambda d: d.update(sourceRevision="main"),
            lambda d: d.update(repository="other/repository"),
            lambda d: d["review"].update(independentReview=False),
            lambda d: d["artifacts"]["runtime"].update(name="../other.tar.gz"),
            lambda d: d["artifacts"]["sources"].update(sha256="invalid"),
            lambda d: d["images"].update(edge=d["images"]["api"]),
            lambda d: d["images"]["api"].update(orderedDiffIDs=[]),
        ):
            candidate = copy.deepcopy(self.manifest)
            mutation(candidate)
            with self.assertRaises(ValueError):
                promotion.validate(candidate, self.version)
        with self.assertRaises(ValueError):
            promotion.names("../release")
        with self.assertRaises(ValueError):
            promotion.parse('{"schema":1,"schema":2}')

    def test_required_run_must_be_exact_successful_main_push(self):
        run = {
            "id": 12,
            "head_sha": self.sha,
            "path": ".github/workflows/validation.yml",
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
            "head_repository": {"full_name": promotion.REPO},
        }
        promotion.assert_run(run, 12, self.sha, run["path"])
        for key, value in (
            ("head_sha", "f" * 40),
            ("event", "pull_request"),
            ("conclusion", "failure"),
            ("head_repository", {"full_name": "other/repo"}),
        ):
            with self.assertRaises(ValueError):
                promotion.assert_run({**run, key: value}, 12, self.sha, run["path"])

    def test_aggregate_codeql_failure_or_missing_check_blocks(self):
        required = [
            "CodeQL",
            "Analyze (actions)",
            "Analyze (python)",
            "Analyze (javascript-typescript)",
            "frontend",
        ]
        checks = [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in required
        ]
        promotion.assert_checks(checks)
        with self.assertRaises(ValueError):
            promotion.assert_checks(checks[1:])
        checks[0]["conclusion"] = "failure"
        with self.assertRaises(ValueError):
            promotion.assert_checks(checks)

    def test_release_must_be_public_prerelease_with_exact_assets(self):
        assets = [
            {
                "name": asset["name"],
                "state": "uploaded",
                "size": asset["bytes"],
                "digest": "sha256:" + asset["sha256"],
            }
            for asset in self.manifest["artifacts"].values()
        ]
        release = {
            "tag_name": self.version,
            "draft": False,
            "prerelease": True,
            "assets": assets,
        }
        promotion.assert_release(release, self.manifest)
        for new in (
            {"draft": True},
            {"prerelease": False},
            {"assets": assets[:-1]},
            {"assets": assets + [assets[0]]},
        ):
            with self.assertRaises(ValueError):
                promotion.assert_release({**release, **new}, self.manifest)
        assets[0]["digest"] = "sha256:" + "f" * 64
        with self.assertRaises(ValueError):
            promotion.assert_release(release, self.manifest)

    def write_asset(self, key, value):
        asset = self.manifest["artifacts"][key]
        path = self.root / asset["name"]
        path.write_bytes(value)
        asset.update(bytes=len(value), sha256=hashlib.sha256(value).hexdigest())
        return path

    def test_source_archive_has_same_reviewed_receipt_and_actual_members(self):
        receipt = {
            "schema": 1,
            "revision": self.sha,
            "candidateArchiveSha256": self.digest,
            "images": self.manifest["images"],
        }
        raw = json.dumps(receipt).encode()
        self.write_asset("receipt", raw)
        source = self.root / self.manifest["artifacts"]["sources"]["name"]

        def bundle(candidate):
            entries = {
                "candidate.json": candidate,
                "origin.txt": b"synthetic official material",
            }
            entries["SHA256SUMS"] = "".join(
                f"{hashlib.sha256(value).hexdigest()}  {name}\n"
                for name, value in entries.items()
            ).encode()
            with tarfile.open(source, "w:gz") as archive:
                for name, value in entries.items():
                    entry = tarfile.TarInfo("container-sources/" + name)
                    entry.size = len(value)
                    archive.addfile(entry, io.BytesIO(value))
            self.write_asset("sources", source.read_bytes())
            item = self.manifest["artifacts"]["sources"]
            self.write_asset(
                "checksums", f"{item['sha256']}  {item['name']}\n".encode()
            )

        bundle(raw)
        promotion.verify_sources(
            self.manifest, promotion.paths(self.manifest, self.root)
        )
        bundle(b"different candidate")
        with self.assertRaises(ValueError):
            promotion.verify_sources(
                self.manifest, promotion.paths(self.manifest, self.root)
            )

    def test_runtime_requires_exact_archive_and_both_configs(self):
        runtime = self.root / "runtime.tar"
        runtime.write_bytes(b"synthetic reviewed runtime")
        self.manifest["candidateArchiveBytes"] = runtime.stat().st_size
        self.manifest["candidateArchiveSha256"] = "sha256:" + promotion.sha(runtime)
        configs = {
            f"shopmate-ai-{service}:acceptance": self.digest
            for service in promotion.SERVICES
        }
        with patch.object(promotion, "archive_configs", return_value=configs):
            promotion.verify_runtime(self.manifest, runtime)
        with patch.object(
            promotion,
            "archive_configs",
            return_value={"shopmate-ai-api:acceptance": self.digest},
        ), self.assertRaises(ValueError):
            promotion.verify_runtime(self.manifest, runtime)
        runtime.write_bytes(b"different bytes")
        with self.assertRaises(ValueError):
            promotion.verify_runtime(self.manifest, runtime)


if __name__ == "__main__":
    unittest.main()
