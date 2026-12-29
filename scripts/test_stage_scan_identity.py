import copy, unittest
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
import sys

buildspec = spec_from_file_location(
    "frozen_build", Path(__file__).with_name("build_stages.py")
)
build = module_from_spec(buildspec)
sys.modules["frozen_build"] = build
buildspec.loader.exec_module(build)
spec = spec_from_file_location("scan", Path(__file__).with_name("scan_stages.py"))
mod = module_from_spec(spec)
spec.loader.exec_module(mod)
findings = mod.findings


class Proof(unittest.TestCase):
    def setUp(self):
        self.src = {
            "configDigest": "sha256:" + "1" * 64,
            "orderedDiffIDs": ["sha256:" + "2" * 64],
        }
        self.report = {
            "Metadata": {
                "ImageID": self.src["configDigest"],
                "DiffIDs": self.src["orderedDiffIDs"],
                "OS": {"Family": "alpine", "Name": "3.24.0"},
            },
            "Results": [
                {
                    "Target": "actual-os",
                    "Class": "os-pkgs",
                    "Packages": [{"Name": "base", "Version": "1"}],
                },
                {
                    "Target": "actual-node",
                    "Class": "lang-pkgs",
                    "Packages": [{"Name": "module", "Version": "1"}],
                },
            ],
        }
        self.sbom = {
            "metadata": {
                "component": {
                    "properties": [
                        {
                            "name": "aquasecurity:trivy:ImageID",
                            "value": self.src["configDigest"],
                        },
                        {
                            "name": "aquasecurity:trivy:DiffID",
                            "value": self.src["orderedDiffIDs"][0],
                        },
                    ]
                }
            },
            "components": [
                {"name": "base", "version": "1"},
                {"name": "module", "version": "1"},
            ],
        }

    def test_identity_and_full_coverage(self):
        counts, coverage = findings(self.report, self.sbom, self.src, ["api:stage"])
        self.assertEqual(sum(counts.values()), 0)
        self.assertEqual(coverage["osPackages"], 1)

    def test_empty_os_inventory(self):
        self.report["Results"][0]["Packages"] = []
        with self.assertRaises(ValueError):
            findings(self.report, self.sbom, self.src, ["api:stage"])

    def test_empty_lang_inventory(self):
        self.report["Results"][1]["Packages"] = []
        with self.assertRaises(ValueError):
            findings(self.report, self.sbom, self.src, ["api:stage"])

    def test_report_binding(self):
        self.report["Metadata"]["ImageID"] = "mismatch"
        with self.assertRaises(ValueError):
            findings(self.report, self.sbom, self.src, ["api:stage"])

    def test_sbom_binding(self):
        self.sbom["metadata"]["component"]["properties"][1]["value"] = "mismatch"
        with self.assertRaises(ValueError):
            findings(self.report, self.sbom, self.src, ["api:stage"])

    def test_sbom_actual_os(self):
        self.sbom["components"][0]["version"] = "wrong"
        with self.assertRaises(ValueError):
            findings(self.report, self.sbom, self.src, ["api:stage"])

    def test_cyclonedx_reordered_property_values_do_not_change_raw_layers(self):
        self.src["orderedDiffIDs"].append("sha256:" + "9" * 64)
        self.report["Metadata"]["DiffIDs"] = self.src["orderedDiffIDs"].copy()
        props = self.sbom["metadata"]["component"]["properties"]
        props.insert(
            1, {"name": "aquasecurity:trivy:DiffID", "value": "sha256:" + "9" * 64}
        )
        self.assertEqual(
            sum(findings(self.report, self.sbom, self.src, [])[0].values()), 0
        )
        self.report["Metadata"]["DiffIDs"].reverse()
        with self.assertRaises(ValueError):
            findings(self.report, self.sbom, self.src, [])

    def test_preserve_every_severity(self):
        self.report["Results"][0]["Vulnerabilities"] = [
            {"Severity": x} for x in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
        ]
        counts, _ = findings(self.report, self.sbom, self.src, ["api:stage"])
        self.assertEqual(sum(counts.values()), 5)


if __name__ == "__main__":
    unittest.main()
