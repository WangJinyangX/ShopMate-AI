"""Pure strict physical Maven and image-vs-supplement role checks."""

import copy
import unittest
import stage_inputs
from stage_scan_schema import normalize_maven_artifact_names


class CoverageTest(unittest.TestCase):
    def test_partition_never_claims_nonobserved_go_coordinate(self):
        linked = {"m": {"kind": "golang", "name": "example.org/m", "version": "v1.0.0"}}
        inv = {
            **linked,
            "go-input:example.org/m@v1.0.0": linked["m"],
            "go-input:example.org/unused@v1.0.0": {
                "kind": "golang",
                "name": "example.org/unused",
                "version": "v1.0.0",
            },
        }
        raw = {
            "Results": [
                {
                    "Packages": [
                        {"Identifier": {"PURL": "pkg:golang/example.org/m@v1.0.0"}}
                    ]
                }
            ]
        }
        r = stage_inputs.edge_image_scope(raw, inv, {})
        self.assertEqual(r["requiredPackages"], 2)
        self.assertEqual(r["actualRequiredCoordinatesObservedByImage"], 1)
        self.assertEqual(
            r["supplementalRequiredCoordinates"],
            [["golang", "example.org/unused", "v1.0.0"]],
        )
        with self.assertRaises(ValueError):
            stage_inputs.check(raw, inv)
        with self.assertRaises(ValueError):
            stage_inputs.edge_image_scope({"Results": []}, inv, {})

    def test_maven_exact_group_name_and_physical_mapping(self):
        purl = "pkg:maven/org.example/library@1.0.0"
        layer = {"Digest": "sha256:" + "a" * 64, "DiffID": "sha256:" + "b" * 64}
        path = "vendor/library.jar"
        raw = {
            "Results": [
                {
                    "Target": path,
                    "Class": "lang-pkgs",
                    "Type": "jar",
                    "Packages": [
                        {
                            "Name": "org.example:library",
                            "Version": "1.0.0",
                            "Identifier": {"PURL": purl, "UID": "a123"},
                            "FilePath": path,
                            "Layer": layer,
                        }
                    ],
                }
            ]
        }
        component = {
            "group": "org.example",
            "name": "library",
            "version": "1.0.0",
            "purl": purl,
            "bom-ref": purl,
            "properties": [
                {"name": "aquasecurity:trivy:" + k, "value": v}
                for k, v in (
                    ("PkgType", "jar"),
                    ("FilePath", path),
                    ("LayerDigest", layer["Digest"]),
                    ("LayerDiffID", layer["DiffID"]),
                )
            ],
        }
        sbom = {"components": [component]}
        derived, proof = normalize_maven_artifact_names(raw, sbom)
        self.assertEqual(sbom["components"][0]["name"], "library")
        self.assertEqual(derived["components"][0]["name"], "org.example:library")
        self.assertEqual(len(proof), 1)
        wrong = copy.deepcopy(sbom)
        wrong["components"][0]["properties"][1]["value"] = "another/library.jar"
        with self.assertRaises(ValueError):
            normalize_maven_artifact_names(raw, wrong)
        with self.assertRaises(ValueError):
            normalize_maven_artifact_names(raw, {"components": [component, component]})
