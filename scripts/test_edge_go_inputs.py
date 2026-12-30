"""Synthetic-only Go stage input proof checks; no Docker or build execution."""

import base64
import copy
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
import tempfile
import unittest
import zipfile

import edge_go_inputs as g
import stage_inputs as stages


def h1(content):
    line = (g.sha(content) + "  go.mod\n").encode("ascii")
    return "h1:" + base64.b64encode(hashlib.sha256(line).digest()).decode("ascii")


def digest(char):
    return char * 64


class ExactGoInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.mod = "example.org/Library"
        self.version = "v1.2.3"
        self.old = "example.org/history"
        self.old_version = "v1.0.0"
        self.mod_data = b"module example.org/Library\n"
        self.old_data = b"module example.org/history\n"
        self.h1 = "h1:" + base64.b64encode(b"a" * 32).decode()
        self.go_mod = b"module shopmate-ai/edge\n"
        self.go_sum = (
            f"{self.mod} {self.version} {self.h1}\n"
            f"{self.mod} {self.version}/go.mod {h1(self.mod_data)}\n"
            f"{self.old} {self.old_version}/go.mod {h1(self.old_data)}\n"
        ).encode()
        prefix = (
            g.CACHE + "/cache/download/" + g.escaped(self.mod) + "/@v/" + self.version
        )
        module = {"Path": self.mod, "Version": self.version}
        self.downloads = [
            module
            | {
                "Info": prefix + ".info",
                "GoMod": prefix + ".mod",
                "Zip": prefix + ".zip",
                "Dir": g.CACHE + "/" + g.escaped(self.mod) + "@" + self.version,
                "Sum": self.h1,
                "GoModSum": h1(self.mod_data),
            }
        ]
        self.selected = [{"Path": g.MAIN, "Main": True}, module]
        self.compiled = [
            {"ImportPath": "stdlib", "Standard": True, "Export": "/cache/std"},
            {"ImportPath": self.mod, "Module": module, "Export": "/cache/dep"},
            {"ImportPath": g.MAIN, "Module": {"Path": g.MAIN, "Main": True}},
        ]
        self.test_graph = [
            {k: v for k, v in row.items() if k != "Export"} for row in self.compiled
        ]
        self.tests = [
            {"Action": "output", "Package": g.MAIN, "Output": "[no test files]\n"},
            {"Action": "skip", "Package": g.MAIN},
        ]
        self.env = {
            "GOOS": "linux",
            "GOHOSTOS": "linux",
            "GOARCH": "amd64",
            "GOHOSTARCH": "amd64",
            "CGO_ENABLED": "0",
            "GOTOOLCHAIN": "local",
            "GOMODCACHE": g.CACHE,
            "GOCACHE": "/cache",
            "GOVERSION": "go1.27.5",
            "GOPROXY": "off",
            "GOSUMDB": "off",
            "GOENV": "off",
            "GOPRIVATE": "",
            "GONOPROXY": "",
            "GONOSUMDB": "",
        }
        meta = {
            "bytes": len(self.mod_data),
            "sha256": g.sha(self.mod_data),
            "h1": h1(self.mod_data),
        }
        oldmeta = {
            "bytes": len(self.old_data),
            "sha256": g.sha(self.old_data),
            "h1": h1(self.old_data),
        }
        self.physical = {
            "modules": [
                {
                    "module": self.mod,
                    "version": self.version,
                    "files": {
                        ".mod": meta,
                        ".info": {
                            "bytes": 23,
                            "sha256": digest("b"),
                            "version": self.version,
                        },
                        ".ziphash": {
                            "bytes": len(self.h1),
                            "sha256": digest("c"),
                            "h1": self.h1,
                        },
                        ".zip": {
                            "bytes": 123,
                            "sha256": digest("d"),
                            "licenseFiles": {"LICENSE": digest("e")},
                        },
                    },
                },
                {
                    "module": self.old,
                    "version": self.old_version,
                    "files": {".mod": oldmeta},
                },
            ],
            "administrative": {},
        }
        self.linked = {
            "stdlib": {"kind": "golang", "name": "stdlib", "version": "v1.27.5"},
            self.mod: {"kind": "golang", "name": self.mod, "version": self.version},
        }
        self.write()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self):
        def write_json(name, obj):
            (self.root / name).write_text(json.dumps(obj) + "\n", encoding="utf-8")

        def write_records(name, obj):
            (self.root / name).write_text(
                "\n".join(json.dumps(row) for row in obj) + "\n", encoding="utf-8"
            )

        (self.root / "go.mod").write_bytes(self.go_mod)
        (self.root / "go.sum").write_bytes(self.go_sum)
        (self.root / "lock-before.txt").write_text(
            g.sha(self.go_mod) + "  go.mod\n" + g.sha(self.go_sum) + "  go.sum\n",
            encoding="utf-8",
        )
        for name in ("download-verify.txt", "compile-verify.txt"):
            (self.root / name).write_text("all modules verified\n", encoding="utf-8")
        write_records("downloads.json", self.downloads)
        write_records("selected.json", self.selected)
        write_records("compile-packages.json", self.compiled)
        write_records("test-packages.json", self.test_graph)
        write_records("test-result.json", self.tests)
        write_json("toolchain.json", self.env)
        write_json("physical-cache.json", self.physical)
        (self.root / "export-sha256.txt").write_text(
            digest("1") + "  /cache/std\n" + digest("2") + "  /cache/dep\n",
            encoding="utf-8",
        )
        (self.root / "extracted-roots.txt").write_text(
            g.CACHE + "/" + g.escaped(self.mod) + "@" + self.version + "\n",
            encoding="utf-8",
        )

    def test_physical_cache_stream_records_all_material_and_rejects_unknown(self):
        source = io.BytesIO()
        prefix = self.mod + "@" + self.version + "/"
        with zipfile.ZipFile(source, "w") as z:
            z.writestr(prefix + "LICENSE", b"license")
            z.writestr(prefix + "go.mod", self.mod_data)
        base = "download/" + g.escaped(self.mod) + "/@v/" + self.version
        files = {
            base + ".zip": source.getvalue(),
            base + ".ziphash": self.h1.encode(),
            base + ".mod": self.mod_data,
            base + ".info": json.dumps({"Version": self.version}).encode(),
            base + ".lock": b"",
            "download/sumdb/sum.golang.org/lookup/module": b"verified metadata",
        }

        class Tar:
            def extractfile(self, entry):
                return io.BytesIO(files[entry.name])

        def stream(cid, path, visitor):
            self.assertEqual(path, g.CACHE + "/cache/download")
            for name, data in files.items():
                entry = SimpleNamespace(
                    name=name, size=len(data), isdir=lambda: False, isfile=lambda: True
                )
                visitor(PurePosixPath(name), entry, Tar())

        proof = g.cache_rows("synthetic", stream)
        row = proof["modules"][0]
        self.assertEqual((row["module"], row["version"]), (self.mod, self.version))
        self.assertEqual(row["files"][".mod"]["h1"], h1(self.mod_data))
        self.assertEqual(row["files"][".zip"]["sha256"], g.sha(files[base + ".zip"]))
        self.assertEqual(len(proof["administrative"]), 2)
        files["download/unexpected"] = b"unreviewed"
        with self.assertRaises(ValueError):
            g.cache_rows("synthetic", stream)

    def test_exact_selected_compiled_and_metadata_only_are_not_conflated(self):
        receipt = g.validate(self.root, self.linked)
        self.assertEqual(
            (
                receipt["selectedCount"],
                receipt["physicalCoordinateCount"],
                receipt["downloadedZipCount"],
                receipt["linkedModuleCount"],
            ),
            (1, 2, 1, 1),
        )
        self.assertEqual(
            receipt["testInvocation"],
            {"terminal": "skip", "passedTests": 0, "noTestFiles": True},
        )
        roles = {r["name"]: r for r in receipt["roles"]}
        self.assertTrue(
            roles[self.mod]["sourceArchive"]
            and roles[self.mod]["compiledPackages"]
            and roles[self.mod]["linked"]
        )
        self.assertFalse(
            roles[self.old]["sourceArchive"]
            or roles[self.old]["selected"]
            or roles[self.old]["compiledPackages"]
        )
        inputs = stages.go_stage_packages(receipt)
        raw = {
            "Results": [
                {
                    "Packages": [
                        {
                            "Identifier": {
                                "PURL": "pkg:golang/example.org/Library@v1.2.3"
                            }
                        }
                    ]
                }
            ]
        }
        with self.assertRaises(ValueError):
            stages.check(raw, inputs)
        raw["Results"][0]["Packages"].append(
            {"Identifier": {"PURL": "pkg:golang/example.org/history@v1.0.0"}}
        )
        self.assertEqual(stages.check(raw, inputs)["requiredPackages"], 2)

    def test_wrong_zip_h1_and_mod_manifest_h1_and_missing_zip_fail(self):
        original = copy.deepcopy(self.physical)
        for field, value in (
            (".ziphash", {"bytes": 47, "sha256": digest("c"), "h1": h1(b"not same")}),
            (".mod", {"bytes": 9, "sha256": digest("a"), "h1": h1(b"not same")}),
            (".zip", None),
        ):
            with self.subTest(field=field):
                self.physical = copy.deepcopy(original)
                if value is None:
                    del self.physical["modules"][0]["files"][field]
                else:
                    self.physical["modules"][0]["files"][field] = value
                self.write()
                with self.assertRaises(ValueError):
                    g.validate(self.root, self.linked)

    def test_actual_scope_drift_and_missing_licenses_fail(self):
        original = copy.deepcopy(self.physical)
        self.physical["modules"][0]["files"][".zip"]["licenseFiles"] = {}
        self.write()
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)
        self.physical = original
        self.env["GOPROXY"] = "https://proxy.golang.org"
        self.write()
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)
        self.env["GOPROXY"] = "off"
        self.selected[1]["Replace"] = {
            "Path": "other.org/unreviewed",
            "Version": "v2.0.0",
        }
        self.write()
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)

    def test_modified_lock_compile_export_and_actual_test_fail_preserve_gate(self):
        (self.root / "go.sum").write_bytes(self.go_sum + b"unexpected")
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)
        self.write()
        (self.root / "export-sha256.txt").write_text(
            digest("1") + "  /cache/std\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)
        self.tests = [{"Action": "fail", "Package": g.MAIN}]
        self.write()
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)

    def test_duplicate_download_or_unknown_source_and_wrong_linked_fail(self):
        self.downloads.append(self.downloads[0])
        self.write()
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)
        self.downloads.pop()
        self.write()
        (self.root / "extracted-roots.txt").write_text(
            g.CACHE + "/example.org/not-reviewed@v1.0.0\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError):
            g.validate(self.root, self.linked)
        self.write()
        with self.assertRaises(ValueError):
            g.validate(
                self.root,
                self.linked
                | {"x": {"name": "example.org/unreviewed", "version": "v1.0.0"}},
            )

    def test_actual_zip_bytes_license_and_cache_escape_rules(self):
        self.assertEqual(g.unescape(g.escaped(self.mod)), self.mod)
        with self.assertRaises(ValueError):
            g.unescape("example.org/!X")
        source = io.BytesIO()
        prefix = self.mod + "@" + self.version + "/"
        with zipfile.ZipFile(source, "w") as z:
            z.writestr(prefix + "LICENSE", b"official-license")
            z.writestr(prefix + "sample/LICENSE", b"test-fixture")
            z.writestr(prefix + "go.mod", self.mod_data)
        data = source.getvalue()
        result = g.zip_material(io.BytesIO(data), len(data), self.mod, self.version)
        self.assertEqual(result["sha256"], g.sha(data))
        self.assertEqual(
            result["licenseFiles"], {"LICENSE": g.sha(b"official-license")}
        )
        invalid = io.BytesIO()
        with zipfile.ZipFile(invalid, "w") as z:
            z.writestr("other.org/not-ours@v1.2.3/LICENSE", b"not-ours")
        with self.assertRaises(ValueError):
            g.zip_material(
                io.BytesIO(invalid.getvalue()),
                len(invalid.getvalue()),
                self.mod,
                self.version,
            )


if __name__ == "__main__":
    unittest.main()
