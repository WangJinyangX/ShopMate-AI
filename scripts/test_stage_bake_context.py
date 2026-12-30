"""Pure checks for the scoped Bake invocation; no images or Docker execution."""

import copy
import io
import json
import os
from pathlib import Path, PurePosixPath
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import build_stages as b


class FrozenBakeContext(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name).resolve() / "private-graph"
        self.out.mkdir()
        self.source = self.out / "source"
        self.source.mkdir()
        self.files = {
            recipe: f"FROM example.invalid/base@sha256:{'a'*64} AS {stage}\nFROM example.invalid/final@sha256:{'b'*64}\n".encode()
            for recipe, stage in b.STAGES.values()
        }
        self.files["README.md"] = b"fixed source\n"
        archive = self.out / "source.tar"
        with tarfile.open(archive, "w") as tar:
            for path, content in self.files.items():
                entry = tarfile.TarInfo(path)
                entry.size = len(content)
                tar.addfile(entry, io.BytesIO(content))
        with tarfile.open(archive) as tar:
            tar.extractall(self.source, filter="data")
        with patch.object(b, "get", return_value="b" * 40):
            self.evidence = b.prepare(
                "dot7-a2-fixture", "a" * 40, self.out, self.source
            )
        self.evidence["sourceArchiveSha256"] = b.sha(archive)
        self.evidence["sourceContextCounts"] = b.archive_context_counts(archive)
        self.definition = self.out / "bake.json"
        self.plan = json.loads(self.definition.read_bytes())

    def replace_definition(self, data):
        self.definition.write_text(json.dumps(data), encoding="utf-8")

    def test_verified_six_targets_run_from_frozen_source_without_entitlements(self):
        with patch.dict(
            os.environ,
            {
                "BUILDX_BAKE_FILE_RELATIVE_PATHS": "0",
                "BUILDX_BAKE_ENTITLEMENTS_FS": "1",
            },
        ), patch.object(b, "run") as docker:
            b.run_scoped_bake(self.out, self.source, self.evidence)
        docker.assert_called_once_with(
            [
                "docker",
                "buildx",
                "bake",
                "--file",
                str(self.definition),
                "--load",
                "--metadata-file",
                str(self.out / "bake-metadata.json"),
                "--progress",
                "plain",
                "candidate",
            ],
            cwd=self.source,
        )
        self.assertEqual(len(self.plan["target"]), 6)
        self.assertEqual({x["context"] for x in self.plan["target"].values()}, {"."})
        proof = json.loads((self.out / "source-context-proof.json").read_bytes())
        self.assertEqual(proof["files"], len(self.files))
        self.assertEqual(proof["contextMode"], "frozen-source-cwd")
        self.assertEqual(proof["bakeDefinitionSha256"], b.sha(self.definition))
        b.validate_context_proof(proof, self.evidence, b.sha(self.definition))
        for changed in (
            proof | {"bakeDefinitionSha256": "a" * 64},
            proof | {"sourceArchiveSha256": "b" * 64},
            proof | {"contextMode": "unreviewed-context"},
            proof | {"files": 0},
            proof | {"files": 1, "directories": 0},
            {k: v for k, v in proof.items() if k != "directories"},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                b.validate_context_proof(changed, self.evidence, b.sha(self.definition))

    def test_reopen_requires_exact_archive_counts_and_bytes(self):
        archive = self.out / "source.tar"
        b.verify_source_archive_counts(self.out, self.evidence)
        for execution in (
            self.evidence | {"sourceContextCounts": {"files": 1, "directories": 0}},
            self.evidence | {"sourceContextCounts": {"files": True, "directories": 0}},
            {k: v for k, v in self.evidence.items() if k != "sourceContextCounts"},
            self.evidence | {"sourceArchiveSha256": "a" * 64},
        ):
            with self.subTest(execution=execution), self.assertRaises(ValueError):
                b.verify_source_archive_counts(self.out, execution)
        with archive.open("ab") as f:
            f.write(b"changed")
        with self.assertRaises(ValueError):
            b.verify_source_archive_counts(self.out, self.evidence)

    def test_no_ambient_context_or_entitlement_weakening(self):
        for env in (
            {"BUILDX_BAKE_FILE_RELATIVE_PATHS": "1"},
            {"BUILDX_BAKE_ENTITLEMENTS_FS": "0"},
        ):
            with self.subTest(env=env), patch.dict(
                os.environ, env, clear=True
            ), patch.object(b, "run") as docker:
                with self.assertRaises(ValueError):
                    b.run_scoped_bake(self.out, self.source, self.evidence)
                docker.assert_not_called()
        self.assertFalse((self.out / "source-context-proof.json").exists())

    def test_modified_bake_targets_and_output_fail_before_execute(self):
        changes = [
            {"context": ".."},
            {"context": str(self.out)},
            {"dockerfile": "../Dockerfile"},
            {"entitlements": ["network.host"]},
            {"contexts": {"private": ".."}},
            {"output": ["type=local,dest=.."]},
        ]
        for change in changes:
            changed = copy.deepcopy(self.plan)
            changed["target"]["api-stage"].update(change)
            self.replace_definition(changed)
            with self.subTest(change=change), patch.object(b, "run") as docker:
                with self.assertRaises(ValueError):
                    b.run_scoped_bake(self.out, self.source, self.evidence)
                docker.assert_not_called()
        self.replace_definition(self.plan)
        (self.out / "bake-metadata.json").write_text("unreviewed", encoding="utf8")
        with patch.object(b, "run") as docker:
            with self.assertRaises(ValueError):
                b.run_scoped_bake(self.out, self.source, self.evidence)
            docker.assert_not_called()

    def test_changed_or_extra_archive_members_fail_before_execute(self):
        for path, content in (
            ("README.md", b"changed source\n"),
            ("untracked.txt", b"extra"),
        ):
            file = self.source / path
            file.write_bytes(content)
            with self.subTest(path=path), patch.object(b, "run") as docker:
                with self.assertRaises(ValueError):
                    b.run_scoped_bake(self.out, self.source, self.evidence)
                docker.assert_not_called()
            if path in self.files:
                file.write_bytes(self.files[path])
            else:
                file.unlink()
        with patch.object(b, "run") as docker:
            with self.assertRaises(ValueError):
                b.run_scoped_bake(self.out, self.out, self.evidence)
            docker.assert_not_called()
        self.assertFalse((self.out / "source-context-proof.json").exists())


if __name__ == "__main__":
    unittest.main()
