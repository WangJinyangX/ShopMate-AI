"""Synthetic-only Go stage input proof checks; no Docker or build execution."""

import base64
import copy
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
import tarfile
import tempfile
import unittest
from unittest.mock import patch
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
        self.module_dir = g.CACHE + "/" + g.escaped(self.mod) + "@" + self.version
        module = {"Path": self.mod, "Version": self.version, "Dir": self.module_dir}
        self.main = {"Path": g.MAIN, "Main": True, "Dir": "/src"}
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
        self.selected = [self.main, module]
        self.export_paths = {
            g.BUILD_CACHE + "/std": digest("1"),
            g.BUILD_CACHE + "/dep": digest("2"),
        }
        self.observed_exports = {
            path: {"bytes": 1, "sha256": h} for path, h in self.export_paths.items()
        }
        self.compiled = [
            {
                "ImportPath": "stdlib",
                "Standard": True,
                "Dir": "/usr/local/go/src/stdlib",
                "Export": g.BUILD_CACHE + "/std",
            },
            {
                "ImportPath": self.mod,
                "Module": module,
                "Dir": self.module_dir,
                "Export": g.BUILD_CACHE + "/dep",
            },
            {"ImportPath": g.MAIN, "Dir": "/src", "Module": self.main},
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
            "GOCACHE": g.BUILD_CACHE,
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
        self.base = {
            "id": "sha256:" + digest("3"),
            "configDigest": "sha256:" + digest("4"),
            "platformId": "sha256:" + digest("4"),
            "descriptorRoot": "sha256:" + digest("3"),
            "selectedManifest": None,
            "platform": "linux/amd64",
            "orderedDiffIDs": ["sha256:" + digest("5")],
        }
        self.stage = {
            "id": "sha256:" + digest("6"),
            "configDigest": "sha256:" + digest("7"),
            "platformId": "sha256:" + digest("7"),
            "descriptorRoot": "sha256:" + digest("6"),
            "selectedManifest": None,
            "platform": "linux/amd64",
            "orderedDiffIDs": ["sha256:" + digest("5"), "sha256:" + digest("8")],
        }
        # Synthetic small graphs, intentionally not the pinned public bytes.
        self.vendors = {
            "example.org/vendor-one": "v1.0.0",
            "example.org/vendor-two": "v2.0.0",
        }
        trees = {}
        manifests = {}
        for root, (module, version) in zip(
            g.VENDOR_MANIFESTS, self.vendors.items(), strict=True
        ):
            raw = (
                "# " + module + " " + version + "\n## explicit\n" + module + "\n"
            ).encode()
            manifests[root] = (len(raw), g.sha(raw), 1)
            meta = {"mode": 0o755, "uid": 0, "gid": 0}
            trees[root] = {
                "manifest": raw.decode(),
                "entries": {
                    "": meta | {"type": "directory"},
                    "modules.txt": meta
                    | {"type": "file", "bytes": len(raw), "sha256": g.sha(raw)},
                    "source.go": meta
                    | {"type": "file", "bytes": 3, "sha256": g.sha(b"src")},
                },
            }
        for name, value in (
            ("VENDOR_MANIFESTS", manifests),
            ("VENDOR_COORDINATE_COUNT", 2),
        ):
            mocked = patch.object(g, name, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        tools = {}
        for root, names in g.TOOL_ROOTS.items():
            tools[root] = {"": meta | {"type": "directory"}} | {
                name: meta | {"type": "file", "bytes": 3, "sha256": g.sha(b"elf")}
                for name in names
            }
        self.compiler = {
            "base": copy.deepcopy(self.base),
            "stage": copy.deepcopy(self.stage),
            "baseTrees": trees,
            "stageTrees": copy.deepcopy(trees),
            "baseTools": tools,
            "stageTools": copy.deepcopy(tools),
        }
        self.write()

    def validate(self, linked=None):
        return g.validate(
            self.root, self.linked if linked is None else linked, self.base, self.stage
        )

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
        selected_before = {
            row["Path"] + "@" + row["Version"]
            for row in self.selected
            if not row.get("Main")
        }
        required = {
            row["Module"]["Path"] + "@" + row["Module"]["Version"]
            for row in self.compiled + self.test_graph
            if row.get("Module")
            and not row["Module"].get("Main")
            and "Path" in row["Module"]
            and "Version" in row["Module"]
        }
        for name, values in (
            ("selected-before.txt", selected_before),
            ("required-modules.txt", required),
        ):
            (self.root / name).write_text(
                "".join(value + "\n" for value in sorted(values)), encoding="utf-8"
            )
        write_records("compile-packages.json", self.compiled)
        write_records("test-packages.json", self.test_graph)
        write_records("test-result.json", self.tests)
        write_json("toolchain.json", self.env)
        write_json("physical-cache.json", self.physical)
        write_json("physical-exports.json", self.observed_exports)
        write_json("compiler-vendor.json", self.compiler)
        (self.root / "export-sha256.txt").write_text(
            "".join(h + "  " + path + "\n" for path, h in self.export_paths.items()),
            encoding="utf-8",
        )
        (self.root / "extracted-roots.txt").write_text(
            g.CACHE + "/" + g.escaped(self.mod) + "@" + self.version + "\n",
            encoding="utf-8",
        )

    def physical_env_fixture(self, values):
        config = json.dumps(
            {
                "os": "linux",
                "architecture": "amd64",
                "rootfs": {
                    "type": "layers",
                    "diff_ids": self.stage["orderedDiffIDs"],
                },
                "config": {"Env": values},
            }
        ).encode()
        digest_value = g.sha(config)
        name = "blobs/sha256/" + digest_value
        manifest = json.dumps([{"Config": name}]).encode()
        saved = self.root / "goenv-image.tar"
        with tarfile.open(saved, "w") as archive:
            for path, data in (("manifest.json", manifest), (name, config)):
                member = tarfile.TarInfo(path)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        self.stage.update(
            {
                "archive": str(saved.resolve()),
                "archiveSha256": g.sha(saved.read_bytes()),
                "configDigest": "sha256:" + digest_value,
                "platformId": "sha256:" + digest_value,
            }
        )
        self.compiler["stage"] = g.image_identity(self.stage)

    def test_positive_required_graph_preserves_selected_metadata_only(self):
        self.selected.append({"Path": self.old, "Version": self.old_version})
        self.write()
        result = self.validate()
        self.assertEqual(result["selectedCount"], 2)
        self.assertEqual(result["requiredSourceCount"], 1)
        self.assertEqual(result["downloadedZipCount"], 1)
        self.assertEqual(result["selectedMetadataOnlyCount"], 1)
        meta = next(x for x in result["roles"] if x["name"] == self.old)
        self.assertTrue(meta["selected"])
        self.assertFalse(meta["sourceArchive"])
        self.assertFalse(meta["extracted"])
        self.assertFalse(meta["linked"])

    def test_positive_discovery_and_descriptor_mismatch_fail(self):
        self.selected.append({"Path": self.old, "Version": self.old_version})
        self.write()
        (self.root / "selected-before.txt").write_text(
            self.mod + "@" + self.version + "\n", encoding="utf8"
        )
        with self.assertRaisesRegex(g.GoEvidenceError, "Selected Go graph"):
            self.validate()
        self.write()
        (self.root / "required-modules.txt").write_text(
            self.old + "@" + self.old_version + "\n", encoding="utf8"
        )
        with self.assertRaisesRegex(g.GoEvidenceError, "Selected Go graph"):
            self.validate()
        self.physical["modules"].pop()
        self.write()
        with self.assertRaisesRegex(g.GoEvidenceError, "verified physical metadata"):
            self.validate()

    def test_empty_goenv_requires_exact_physical_off(self):
        self.env["GOENV"] = ""
        self.physical_env_fixture(["GOENV=off"])
        self.write()
        self.assertEqual(
            g.validate(self.root, self.linked, self.base, self.stage)["toolchain"][
                "GOENV"
            ],
            "",
        )
        for values in ([], ["GOENV=on"], ["GOENV=off", "GOENV=off"]):
            self.physical_env_fixture(values)
            self.write()
            with self.assertRaisesRegex(g.GoEvidenceError, "Unexpected Go toolchain"):
                g.validate(self.root, self.linked, self.base, self.stage)

    def test_empty_goenv_rejects_mismatched_archive_or_config_or_abi(self):
        self.env["GOENV"] = ""
        self.physical_env_fixture(["GOENV=off"])
        self.write()
        clone = copy.deepcopy(self.stage)
        clone["archiveSha256"] = digest("a")
        self.assertFalse(g.physical_goenv_off(clone))
        clone = copy.deepcopy(self.stage)
        clone["configDigest"] = "sha256:" + digest("a")
        self.assertFalse(g.physical_goenv_off(clone))
        self.env["CGO_ENABLED"] = "1"
        self.write()
        with self.assertRaisesRegex(g.GoEvidenceError, "Unexpected Go toolchain"):
            g.validate(self.root, self.linked, self.base, self.stage)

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
        receipt = self.validate()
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
        with self.assertRaises(ValueError):
            stages.check(raw, inputs)
        self.assertEqual(receipt["compilerVendorCoordinateCount"], 2)
        raw["Results"][0]["Packages"].extend(
            {"Identifier": {"PURL": "pkg:golang/" + name + "@" + version}}
            for name, version in (self.vendors | {"toolchain": "v1.27.5"}).items()
        )
        self.assertEqual(stages.check(raw, inputs)["requiredPackages"], 5)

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
                    self.validate()

    def test_actual_scope_drift_and_missing_licenses_fail(self):
        original = copy.deepcopy(self.physical)
        self.physical["modules"][0]["files"][".zip"]["licenseFiles"] = {}
        self.write()
        with self.assertRaises(ValueError):
            self.validate()
        self.physical = original
        self.env["GOPROXY"] = "https://proxy.golang.org"
        self.write()
        with self.assertRaises(ValueError):
            self.validate()
        self.env["GOPROXY"] = "off"
        self.selected[1]["Replace"] = {
            "Path": "other.org/unreviewed",
            "Version": "v2.0.0",
        }
        self.write()
        with self.assertRaises(ValueError):
            self.validate()

    def test_modified_lock_compile_export_and_actual_test_fail_preserve_gate(self):
        (self.root / "go.sum").write_bytes(self.go_sum + b"unexpected")
        with self.assertRaises(ValueError):
            self.validate()
        self.write()
        (self.root / "export-sha256.txt").write_text(
            digest("1") + "  " + g.BUILD_CACHE + "/std\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError):
            self.validate()
        self.tests = [{"Action": "fail", "Package": g.MAIN}]
        self.write()
        with self.assertRaises(ValueError):
            self.validate()

    def test_duplicate_download_or_unknown_source_and_wrong_linked_fail(self):
        self.downloads.append(self.downloads[0])
        self.write()
        with self.assertRaises(ValueError):
            self.validate()
        self.downloads.pop()
        self.write()
        (self.root / "extracted-roots.txt").write_text(
            g.CACHE + "/example.org/not-reviewed@v1.0.0\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError):
            self.validate()
        self.write()
        with self.assertRaises(ValueError):
            self.validate(
                self.linked
                | {"x": {"name": "example.org/unreviewed", "version": "v1.0.0"}}
            )

    def test_exact_package_source_and_longest_owner(self):
        original = copy.deepcopy(self.compiled)
        for change in (
            {"ImportPath": "other.example/package"},
            {"Dir": "/unrelated/package"},
            {"Module": self.compiled[1]["Module"] | {"Dir": "/tmp/not-ours"}},
            {"ImportPath": self.mod + "/part", "Dir": self.module_dir},
        ):
            self.compiled = copy.deepcopy(original)
            self.compiled[1].update(change)
            self.write()
            with self.assertRaises(ValueError):
                self.validate()
        self.compiled = copy.deepcopy(original)
        self.compiled[1].update(
            {"ImportPath": self.mod + "/part", "Dir": self.module_dir + "/part"}
        )
        self.write()
        self.validate()
        # A longer selected nested module owns its imports.
        new = self.mod + "/part"
        cached = copy.deepcopy(self.physical["modules"][0])
        cached["module"] = new
        self.physical["modules"].append(cached)
        self.go_sum += (
            f"{new} {self.version} {self.h1}\n"
            f"{new} {self.version}/go.mod {h1(self.mod_data)}\n"
        ).encode()
        actual = self.module_dir.rsplit("@", 1)[0] + "/part@" + self.version
        prefix = g.CACHE + "/cache/download/" + g.escaped(new) + "/@v/" + self.version
        selected = {"Path": new, "Version": self.version, "Dir": actual}
        self.selected.append(selected)
        self.downloads.append(
            self.downloads[0]
            | selected
            | {
                "Info": prefix + ".info",
                "GoMod": prefix + ".mod",
                "Zip": prefix + ".zip",
            }
        )
        self.write()
        with (self.root / "extracted-roots.txt").open("a", encoding="utf8") as f:
            f.write(actual + "\n")
        with self.assertRaisesRegex(ValueError, "longest module owner"):
            self.validate()

    def test_orphan_ziphash_and_declared_export_not_actual(self):
        self.physical["modules"][1]["files"][".ziphash"] = {
            "bytes": 47,
            "sha256": digest("c"),
            "h1": self.h1,
        }
        self.write()
        with self.assertRaisesRegex(ValueError, "Orphan"):
            self.validate()
        del self.physical["modules"][1]["files"][".ziphash"]
        self.export_paths[g.BUILD_CACHE + "/std"] = digest("9")
        self.write()
        with self.assertRaisesRegex(ValueError, "export bytes"):
            self.validate()
        self.export_paths[g.BUILD_CACHE + "/std"] = digest("1")
        del self.observed_exports[g.BUILD_CACHE + "/dep"]
        self.write()
        with self.assertRaisesRegex(ValueError, "export bytes"):
            self.validate()

    def test_capture_reads_actual_allowlisted_export_bytes(self):
        files = {
            "go-build/std": b"one",
            "go-build/dep": b"two",
            "go-build/unrelated": b"not retained",
        }
        entries = {"go-build": None} | files

        class Tar:
            def extractfile(self, entry):
                return io.BytesIO(files[entry.name])

        def stream(cid, path, visitor):
            self.assertEqual(path, g.BUILD_CACHE)
            for path, data in entries.items():
                visitor(
                    PurePosixPath(path),
                    SimpleNamespace(
                        name=path,
                        size=len(data or b""),
                        isdir=lambda: data is None,
                        isfile=lambda: data is not None,
                    ),
                    Tar(),
                )

        expected = {
            g.BUILD_CACHE + "/std": g.sha(b"one"),
            g.BUILD_CACHE + "/dep": g.sha(b"two"),
        }
        self.assertEqual(
            g.capture_exports("synthetic", stream, expected),
            {k: {"bytes": 3, "sha256": v} for k, v in expected.items()},
        )
        del entries["go-build/std"]
        with self.assertRaisesRegex(ValueError, "Missing actual"):
            g.capture_exports("synthetic", stream, expected)
        entries["go-build/std"] = None
        with self.assertRaisesRegex(ValueError, "non-regular"):
            g.capture_exports("synthetic", stream, expected)

    def test_compiler_vendor_real_tree_and_stage_identity(self):
        original = copy.deepcopy(self.compiler)
        root = next(iter(g.VENDOR_MANIFESTS))
        self.compiler["stageTrees"][root]["entries"]["source.go"]["sha256"] = digest(
            "a"
        )
        self.write()
        with self.assertRaisesRegex(ValueError, "source differs"):
            self.validate()
        self.compiler = copy.deepcopy(original)
        for which in ("stageTrees", "baseTrees"):
            tree = self.compiler[which][root]
            tree["manifest"] += "unreviewed\n"
            tree["entries"]["modules.txt"]["sha256"] = g.sha(tree["manifest"].encode())
            tree["entries"]["modules.txt"]["bytes"] += len("unreviewed\n")
        self.write()
        with self.assertRaisesRegex(ValueError, "manifest identity differs"):
            self.validate()
        self.compiler = copy.deepcopy(original)
        self.compiler["stageTools"]["/usr/local/go/bin"]["go"]["sha256"] = digest("6")
        self.write()
        with self.assertRaisesRegex(ValueError, "executables differ"):
            self.validate()
        self.compiler = copy.deepcopy(original)
        self.compiler["stage"]["configDigest"] = "sha256:" + digest("a")
        self.write()
        with self.assertRaisesRegex(ValueError, "not bound"):
            self.validate()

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
