"""Pure reviewed scope gate checks; no Docker, network or actual credentials."""

import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from reviewed_stage_scope import (
    ReviewedStageScope,
    raw_occurrences,
    stock_scope_matches,
    supplemental_dispositions,
)


class ScopeGateTests(unittest.TestCase):
    def test_raw_secret_value_never_used_in_fingerprint(self):
        report = {
            "Results": [
                {
                    "Target": "public/fixture",
                    "Secrets": [
                        {
                            "RuleID": "example",
                            "Severity": "HIGH",
                            "StartLine": 1,
                            "EndLine": 2,
                            "Match": "synthetic-not-a-credential",
                        }
                    ],
                }
            ]
        }
        a, c = raw_occurrences(report)
        report["Results"][0]["Secrets"][0][
            "Match"
        ] = "different-synthetic-not-a-credential"
        b, d = raw_occurrences(report)
        self.assertEqual(a, b)
        self.assertEqual(c["Secrets"], 1)
        self.assertEqual(c, d)

    def test_no_dossier_cannot_accept_nonzero_or_pending(self):
        gate = ReviewedStageScope(
            Path("."), "a" * 40, "b" * 40, "c" * 64, None, None, None, {}, []
        )
        row = {"consumers": ["api:final"], "status": "measured"}
        clean = {"Results": []}
        _, counts = raw_occurrences(clean)
        self.assertEqual(gate.review(row, clean, counts)["reviewedFindings"], 0)
        pending = {**row, "status": "image_measured_supplemental_required"}
        with self.assertRaises(ValueError):
            gate.review(pending, clean, counts)
        raw = {
            "Results": [
                {
                    "Target": "sample",
                    "Vulnerabilities": [
                        {
                            "PkgName": "example",
                            "InstalledVersion": "1",
                            "VulnerabilityID": "TEST",
                            "Severity": "HIGH",
                        }
                    ],
                }
            ]
        }
        _, counts = raw_occurrences(raw)
        with self.assertRaises(ValueError):
            gate.review(row, raw, counts)

    def test_counts_not_replaceable(self):
        gate = ReviewedStageScope(
            Path("."), "a" * 40, "b" * 40, "c" * 64, None, None, None, {}, []
        )
        row = {"consumers": ["api:final"], "status": "measured"}
        with self.assertRaisesRegex(ValueError, "Original finding count differs"):
            gate.review(row, {"Results": []}, {"HIGH": 99})

    def test_stock_tuple_cannot_substitute_application_package(self):
        import json

        policy = json.loads(
            Path(__file__).with_name("reviewed-stage-policy.json").read_bytes()
        )
        name, version, pid, purl, uid, path_hash, packed, diff = policy[
            "stockPackageBindings"
        ][0]
        self.assertEqual(name, "glob")
        path = "usr/local/lib/node_modules/npm/node_modules/glob/package.json"
        layer = {"Digest": packed, "DiffID": diff}
        ident = {"PURL": purl, "UID": uid}
        pkg = {
            "Name": name,
            "Version": version,
            "ID": pid,
            "Identifier": ident,
            "FilePath": path,
            "Layer": layer,
        }
        vuln = {
            "PkgName": name,
            "InstalledVersion": version,
            "PkgID": pid,
            "PkgIdentifier": ident,
            "PkgPath": path,
            "Layer": layer,
            "VulnerabilityID": "SYNTHETIC",
            "Severity": "HIGH",
        }
        result = {
            "Type": "node-pkg",
            "Target": "Node.js",
            "Packages": [pkg],
            "Vulnerabilities": [vuln],
        }
        image = {"orderedPackedLayers": [packed], "orderedDiffIDs": [diff]}
        projected = lambda: raw_occurrences({"Results": [result]})[0][0]
        self.assertTrue(stock_scope_matches(projected(), image, policy))
        # Same tuple/UID/official target/hash of original finding, but the physical package is an app package.
        pkg["FilePath"] = vuln["PkgPath"] = "app/node_modules/glob/package.json"
        self.assertFalse(stock_scope_matches(projected(), image, policy))
        pkg["FilePath"] = vuln["PkgPath"] = path
        self.assertFalse(
            stock_scope_matches(
                projected(), {**image, "orderedDiffIDs": ["sha256:" + "0" * 64]}, policy
            )
        )
        result["Packages"].append(copy.deepcopy(pkg))
        self.assertFalse(stock_scope_matches(projected(), image, policy))

    def test_vendor_scope_does_not_cover_same_application_coordinate(self):
        key = ("example.org/module", "1")
        finding = {"id": "SYNTHETIC", "modified": "2026-01-01T00:00:00Z"}
        manifests = ["vendor/modules.txt"]
        vendor = {key: manifests}
        allowed = {
            (*key, finding["id"], finding["modified"]): ("reviewed-vendor", manifests)
        }
        metadata = {
            "selected": True,
            "sourceArchive": False,
            "extracted": False,
            "compiledPackages": [],
            "testGraphPackages": [],
            "linked": False,
        }
        self.assertEqual(
            supplemental_dispositions(key, finding, {}, vendor, allowed),
            ["reviewed-vendor"],
        )
        self.assertEqual(
            supplemental_dispositions(key, finding, {key: metadata}, vendor, allowed),
            ["reviewed-vendor", "selected-metadata-only"],
        )
        for field in (
            "sourceArchive",
            "extracted",
            "compiledPackages",
            "testGraphPackages",
            "linked",
        ):
            with self.subTest(field=field), self.assertRaisesRegex(
                ValueError, "Actual downloaded or used Go source"
            ):
                supplemental_dispositions(
                    key, finding, {key: {**metadata, field: True}}, vendor, allowed
                )
