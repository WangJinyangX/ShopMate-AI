"""Pure contract cases for known Trivy/CycloneDX representations."""

import copy
import unittest

from scan_stages import stage_scan_timeout
from stage_inputs import check
from stage_scan_schema import normalize_packages, normalize_scoped_npm

D = "sha256:" + "1" * 64
P = "sha256:" + "2" * 64


def props(pid, kind, path=None):
    entries = {
        "PkgID": pid,
        "PkgType": kind,
        "LayerDiffID": D,
        "LayerDigest": P,
    }
    if path is not None:
        entries["FilePath"] = path
    return [{"name": "aquasecurity:trivy:" + k, "value": v} for k, v in entries.items()]


def scoped_npm(uid, path, ref):
    name = "@scope/component"
    version = "1.2.3"
    purl = "pkg:npm/%40scope/component@1.2.3"
    raw = {
        "Name": name,
        "ID": name + "@" + version,
        "Version": version,
        "Identifier": {"UID": uid, "PURL": purl},
        "Layer": {"DiffID": D, "Digest": P},
        "FilePath": path,
    }
    cdx = {
        "group": "@scope",
        "name": "component",
        "version": version,
        "purl": purl,
        "bom-ref": ref,
        "properties": props(raw["ID"], "node-pkg", path),
    }
    return raw, cdx


class StageSchema(unittest.TestCase):
    def test_scoped_npm_distinct_physical_same_purl(self):
        a, b = scoped_npm(
            "a" * 16,
            "app/node_modules/@scope/component/package.json",
            "11111111-1111-4111-8111-111111111111",
        )
        c, d = scoped_npm(
            "b" * 16,
            "app/node_modules/@scope/component/dist/package.json",
            "22222222-2222-4222-8222-222222222222",
        )
        report = {
            "Results": [
                {
                    "Target": "Node.js",
                    "Class": "lang-pkgs",
                    "Type": "node-pkg",
                    "Packages": [a, c],
                }
            ]
        }
        sbom = {"components": [b, d]}
        before = copy.deepcopy((report, sbom))
        result, proof = normalize_scoped_npm(report, sbom)
        self.assertEqual(
            [x["name"] for x in result["components"]],
            ["@scope/component", "@scope/component"],
        )
        self.assertEqual(len(proof), 2)
        self.assertEqual((report, sbom), before)
        for field in ("version", "group", "name", "bom-ref"):
            with self.subTest(field=field):
                bad = copy.deepcopy(sbom)
                bad["components"][0][field] = (
                    bad["components"][1][field] if field == "bom-ref" else "different"
                )
                with self.assertRaises(ValueError):
                    normalize_scoped_npm(report, bad)
        bad = copy.deepcopy(sbom)
        next(
            x
            for x in bad["components"][0]["properties"]
            if x["name"].endswith(":FilePath")
        )["value"] = "app/another/package.json"
        with self.assertRaises(ValueError):
            normalize_scoped_npm(report, bad)

    def test_exact_go_case_retained_in_physical_check(self):
        name = "github.com/CaseSensitive/library"
        version = "v1.2.3"
        purl = "pkg:golang/github.com/casesensitive/library@v1.2.3"
        pid = name + "@" + version
        raw = {
            "Name": name,
            "ID": pid,
            "Version": version,
            "Identifier": {"UID": "a" * 16, "PURL": purl},
            "Layer": {"DiffID": D, "Digest": P},
        }
        report = {
            "Results": [
                {
                    "Target": "caddy",
                    "Class": "lang-pkgs",
                    "Type": "gobinary",
                    "Packages": [raw],
                }
            ]
        }
        sbom = {
            "components": [
                {
                    "name": name,
                    "version": version,
                    "purl": purl,
                    "bom-ref": purl,
                    "properties": props(pid, "gobinary"),
                }
            ]
        }
        inv = {"actual-link": {"kind": "golang", "name": name, "version": version}}
        with self.assertRaises(ValueError):
            check(report, inv)
        self.assertEqual(check(report, inv, sbom)["requiredPackages"], 1)
        bad = copy.deepcopy(sbom)
        bad["components"][0]["name"] = name.lower()
        with self.assertRaises(ValueError):
            check(report, inv, bad)
        collision = {
            **inv,
            "different": {"kind": "golang", "name": name.lower(), "version": version},
        }
        with self.assertRaises(ValueError):
            check(report, collision, sbom)

    def test_debian_epoch_and_versionless_go_root_projection(self):
        name = "libfixture"
        version = "2.3"
        release = "4"
        epoch = 1
        canonical = "1:2.3-4"
        pid = name + "@" + canonical
        purl = "pkg:deb/debian/libfixture@2.3-4?arch=amd64&distro=debian-13&epoch=1"
        deb = {
            "Name": name,
            "ID": pid,
            "Version": version,
            "Release": release,
            "Epoch": epoch,
            "Arch": "amd64",
            "Identifier": {"UID": "a" * 16, "PURL": purl},
            "Layer": {"DiffID": D, "Digest": P},
        }
        gopurl = "pkg:golang/fixture"
        root = {
            "Name": "fixture",
            "ID": "fixture",
            "Relationship": "root",
            "Identifier": {"UID": "b" * 16, "PURL": gopurl},
            "Layer": {"DiffID": D, "Digest": P},
        }
        report = {
            "Metadata": {"OS": {"Family": "debian", "Name": "13"}},
            "Results": [
                {
                    "Target": "debian",
                    "Class": "os-pkgs",
                    "Type": "debian",
                    "Packages": [deb],
                },
                {
                    "Target": "go",
                    "Class": "lang-pkgs",
                    "Type": "gobinary",
                    "Packages": [root],
                },
            ],
        }
        sbom = {
            "components": [
                {
                    "name": name,
                    "version": canonical,
                    "purl": purl,
                    "bom-ref": purl,
                    "properties": props(pid, "debian"),
                },
                {
                    "name": "fixture",
                    "purl": gopurl,
                    "bom-ref": gopurl,
                    "properties": props("fixture", "gobinary"),
                },
            ]
        }
        before = copy.deepcopy(report)
        derived, proof = normalize_packages(report, sbom)
        self.assertEqual(len(proof), 2)
        self.assertEqual(derived["Results"][0]["Packages"][0]["Version"], canonical)
        self.assertIsNone(derived["Results"][1]["Packages"][0]["Version"])
        self.assertEqual(report, before)
        bad = copy.deepcopy(report)
        bad["Results"][0]["Packages"][0]["Epoch"] = 2
        with self.assertRaises(ValueError):
            normalize_packages(bad, sbom)
        bad = copy.deepcopy(report)
        bad["Results"][1]["Packages"][0]["Relationship"] = "unknown"
        with self.assertRaises(ValueError):
            normalize_packages(bad, sbom)

    def test_timeout_is_only_larger_go_compiler_scope(self):
        self.assertEqual(stage_scan_timeout(["edge:stage"]), ["--timeout", "25m"])
        for role in ("api:stage", "web:stage", "edge:final", "scanner-toolchain"):
            self.assertEqual(stage_scan_timeout([role]), [])


if __name__ == "__main__":
    unittest.main()
