import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import container_candidate as cand
from container_layers import write_runtime_archive
from test_container_layers import digest, encode, make_tar
from verify_source_bundle import verify as verify_sources


def source_tar(path, kind="good"):
    content = b"recipe"
    sha = hashlib.sha256(content).hexdigest()
    ledger = f"{sha}  recipes/a\n{sha}  recipes/b\n".encode()
    if kind == "wrongsum":
        ledger = ledger.replace(sha.encode(), b"0" * 64)
    if kind == "duplicate-ledger":
        ledger += ledger
    if kind == "missing":
        ledger = ledger.splitlines(keepends=True)[0]
    with tarfile.open(path, "w:gz") as f:

        def add(name, data):
            e = tarfile.TarInfo("container-sources/" + name)
            e.size = len(data)
            f.addfile(e, io.BytesIO(data))

        add("recipes/a", content)
        link = tarfile.TarInfo("container-sources/recipes/b")
        link.type = tarfile.SYMTYPE
        link.linkname = {"escape": "../outside", "dangling": "absent"}.get(kind, "a")
        f.addfile(link)
        add("SHA256SUMS", ledger)
        if kind == "extra":
            add("unexpected", b"unexpected")
        if kind == "duplicate-path":
            add("recipes/a", content)
        if kind == "special":
            bad = tarfile.TarInfo("container-sources/fifo")
            bad.type = tarfile.FIFOTYPE
            f.addfile(bad)


class SourcePackageTests(unittest.TestCase):
    def test_verified_actual_members_and_sibling_link(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sources.tgz"
            source_tar(p)
            self.assertEqual(verify_sources(p), 2)

    def test_rejects_extra_missing_tampered_and_unsafe_members(self):
        for failure in (
            "wrongsum",
            "duplicate-ledger",
            "missing",
            "extra",
            "escape",
            "dangling",
            "duplicate-path",
            "special",
        ):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as d:
                p = Path(d) / "sources.tgz"
                source_tar(p, failure)
                with self.assertRaises(ValueError):
                    verify_sources(p)


def runtime_fixture(path, revision):
    entries = []
    rows = []
    meta = {}
    for name, tag in cand.TAGS.items():
        data = make_tar([("app/identity", name.encode())])
        d = digest(data)
        runtime = {
            "Labels": {"org.opencontainers.image.revision": revision},
            "Cmd": [name],
        }
        cfg = encode(
            {
                "os": "linux",
                "architecture": "amd64",
                "rootfs": {"type": "layers", "diff_ids": [d]},
                "config": runtime,
            }
        )
        configname = "configs/" + name + ".json"
        layername = f"layers/{name}/layer.tar"
        entries.extend(((configname, cfg), (layername, data)))
        rows.append({"Config": configname, "Layers": [layername], "RepoTags": [tag]})
        meta[tag] = {
            "Id": digest(cfg),
            "Os": "linux",
            "Architecture": "amd64",
            "Config": runtime,
            "RootFS": {"Layers": [d]},
        }
    entries.extend(
        (("manifest.json", encode(rows)), ("out-of-scope.json", b"diagnostics"))
    )
    path.write_bytes(make_tar(entries))
    return meta


class CandidateTests(unittest.TestCase):
    def test_normalized_candidate_excludes_unselected_objects_and_binds_source(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            original = root / "original.tar"
            runtime = root / "runtime.tar"
            receipt = root / "receipt.json"
            sha = "a" * 40
            meta = runtime_fixture(original, sha)
            with patch.object(
                cand, "inspect", side_effect=lambda t: meta[t]
            ), patch.object(cand.subprocess, "run"):
                cand.prepare(original, runtime, receipt, sha)
                valid = cand.verify(
                    runtime, receipt, sha, original, require_local_id=True
                )
                self.assertNotEqual(
                    valid["candidateArchiveSha256"], valid["originalArchiveSha256"]
                )
                self.assertEqual(
                    valid["images"]["api"]["orderedDiffIDs"],
                    meta[cand.TAGS["api"]]["RootFS"]["Layers"],
                )
                with tarfile.open(runtime) as f:
                    self.assertNotIn("out-of-scope.json", f.getnames())
                    self.assertEqual(len(f.getnames()), 5)
                for kind in ("revision", "runtime", "original", "receipt", "live"):
                    with self.subTest(kind=kind):
                        content = runtime.read_bytes()
                        orig = original.read_bytes()
                        record = receipt.read_bytes()
                        live = meta[cand.TAGS["api"]]["Id"]
                        if kind == "runtime":
                            runtime.write_bytes(content + b"x")
                        if kind == "original":
                            original.write_bytes(orig + b"x")
                        if kind == "receipt":
                            obj = json.loads(record)
                            obj["images"]["api"]["configDigest"] = "sha256:" + "b" * 64
                            receipt.write_bytes(encode(obj))
                        if kind == "live":
                            meta[cand.TAGS["api"]]["Id"] = "sha256:" + "b" * 64
                        with self.assertRaises(ValueError):
                            cand.verify(
                                runtime,
                                receipt,
                                "b" * 40 if kind == "revision" else sha,
                                original,
                                require_local_id=True,
                            )
                        runtime.write_bytes(content)
                        original.write_bytes(orig)
                        receipt.write_bytes(record)
                        meta[cand.TAGS["api"]]["Id"] = live

    def test_rejects_ambiguous_or_missing_approved_tag(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            original = root / "original.tar"
            runtime_fixture(original, "a" * 40)
            for i, tags in enumerate(
                (["example:unexpected"], [cand.TAGS["api"]], [cand.TAGS["api"]] * 2)
            ):
                with self.subTest(tags=tags), self.assertRaises(ValueError):
                    write_runtime_archive(original, root / f"out{i}.tar", tags)
