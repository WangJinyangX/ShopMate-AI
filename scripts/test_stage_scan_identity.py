import json
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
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

    def test_non_root_cache_is_shared_by_cli_actions_and_read_only_db_probe(self):
        scanner = {"ref": "sha256:" + "f" * 64}
        cache = mod.cache_mount(Path("private-cache"))
        self.assertEqual(cache, "type=bind,source=private-cache,target=/trivy-cache")
        cmd = mod.trivy_command(scanner, cache)
        for action in (
            ["image", "--download-db-only"],
            ["image", "--download-java-db-only"],
            ["version", "--format", "json"],
        ):
            full = cmd + action
            self.assertEqual(full[:5], ["docker", "run", "--rm", "--pull", "never"])
            self.assertEqual(
                full[5:10],
                ["--mount", cache, scanner["ref"], "--cache-dir", "/trivy-cache"],
            )
            self.assertNotIn("--user", full)
        hashes = "\n".join(
            "a" * 64 + "  " + name
            for name in (
                "db/trivy.db",
                "db/metadata.json",
                "java-db/trivy-java.db",
                "java-db/metadata.json",
            )
        )
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        with patch.object(
            mod,
            "get",
            side_effect=[
                hashes,
                json.dumps({"Version": 2, "NextUpdate": future}),
                json.dumps({"Version": 1, "NextUpdate": future}),
            ],
        ) as get:
            self.assertEqual(len(mod.database_state(scanner, cache)["hashes"]), 4)
        self.assertEqual(get.call_count, 3)
        for call, expected in zip(
            get.call_args_list,
            (
                "cd /trivy-cache && sha256sum db/trivy.db db/metadata.json java-db/trivy-java.db java-db/metadata.json",
                "cat /trivy-cache/db/metadata.json",
                "cat /trivy-cache/java-db/metadata.json",
            ),
        ):
            self.assertEqual(
                call.args,
                (
                    "docker",
                    "run",
                    "--rm",
                    "--pull",
                    "never",
                    "--network",
                    "none",
                    "--entrypoint",
                    "/bin/sh",
                    "--mount",
                    cache + ",readonly",
                    scanner["ref"],
                    "-c",
                    expected,
                ),
            )

    def test_actual_scan_and_convert_command_contract_uses_non_root_cache(self):
        scanner = {"ref": "sha256:" + "f" * 64}
        cache = mod.cache_mount(Path("private-cache"))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            archive = out / "actual.tar"
            archive.write_bytes(b"synthetic archive for command contract")
            src = {
                **self.src,
                "id": self.src["configDigest"],
                "ref": "exact-image",
                "archive": str(archive),
                "archiveSha256": mod.digest(archive),
            }
            folder = out / src["id"].replace(":", "-")

            def simulated_cli(*args):
                action = args[args.index(scanner["ref"]) + 3]
                path, content = (
                    (folder / "vuln.json", self.report)
                    if action == "image"
                    else (folder / "sbom.cdx.json", self.sbom)
                )
                path.write_text(json.dumps(content), encoding="utf-8")

            with patch.object(
                mod, "run", side_effect=simulated_cli
            ) as run, patch.object(mod.stage_inputs, "installed", return_value={}):
                result = mod.scan_one(src, ["api:stage"], scanner, cache, out)
            self.assertEqual(result["status"], "measured")
            self.assertEqual(run.call_count, 2)
            for call, action in zip(run.call_args_list, ("image", "convert")):
                args = list(call.args)
                self.assertEqual(
                    args[
                        args.index(scanner["ref"]) + 1 : args.index(scanner["ref"]) + 4
                    ],
                    ["--cache-dir", "/trivy-cache", action],
                )
                self.assertIn(cache, args)
                self.assertEqual(args[args.index("--network") + 1], "none")
                self.assertIn(
                    f"type=bind,source={archive.parent.resolve()},target=/input,readonly",
                    args,
                )
                self.assertNotIn("--user", args)
            image_args = list(run.call_args_list[0].args)
            for flag in (
                "--offline-scan",
                "--skip-db-update",
                "--skip-java-db-update",
                "--list-all-pkgs",
            ):
                self.assertIn(flag, image_args)
            self.assertEqual(
                image_args[image_args.index("--scanners") + 1], "vuln,secret"
            )
            self.assertEqual(
                image_args[image_args.index("--severity") + 1],
                "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL",
            )

    def test_preserve_every_severity(self):
        self.report["Results"][0]["Vulnerabilities"] = [
            {"Severity": x} for x in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
        ]
        counts, _ = findings(self.report, self.sbom, self.src, ["api:stage"])
        self.assertEqual(sum(counts.values()), 5)


if __name__ == "__main__":
    unittest.main()
