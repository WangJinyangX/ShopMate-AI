import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch
import protocol_helpers as p


class ProtocolHelpers(unittest.TestCase):
    def test_source(self):
        root = Path(__file__).resolve().parents[1]
        compose = (root / p.COMPOSE).read_text(encoding="utf8")
        recipe = (root / p.RECIPE).read_text(encoding="utf8")
        mailpit, s3mock = p.subjects(compose, recipe)
        self.assertTrue(mailpit.startswith("axllent/mailpit@sha256:"))
        self.assertTrue(s3mock.startswith("adobe/s3mock@sha256:"))
        for bad in (
            compose.replace(p.MAILPIT_IMAGE, "mailpit:latest"),
            compose + "\n    image: unknown:latest\n",
            compose.replace("mailpit.Dockerfile", "other.Dockerfile"),
        ):
            with self.assertRaises(ValueError):
                p.subjects(bad, recipe)
        with self.assertRaises(ValueError):
            p.subjects(compose, recipe + "\nFROM busybox:latest\n")

    def test_actual_derivation_binding(self):
        dig = lambda x: "sha256:" + x * 64
        upstream = {"configDigest": dig("1"), "orderedDiffIDs": [dig("a")]}
        maintained = {
            "ref": "shopmate-ai-mailpit-acceptance:dot7-a2-example",
            "configDigest": dig("2"),
            "descriptorRoot": dig("3"),
            "platform": "linux/amd64",
            "orderedDiffIDs": [dig("a"), dig("b")],
        }
        recipe = b"example"
        before = {
            "files": {"mailpit": {"sha256": "1" * 64}},
            "config": {},
            "packages": {k: v[0] for k, v in p.FIXED.items()},
        }
        after = {**before, "packages": {k: v[1] for k, v in p.FIXED.items()}}
        role = {"upstream": before, "maintained": after}
        receipt = {
            "revision": "f" * 40,
            "recipeSha256": hashlib.sha256(recipe).hexdigest(),
            "tag": maintained["ref"],
            "base": upstream,
            "maintained": maintained,
            "physicalRole": role,
        }
        meta = {"containerimage.digest": dig("3")}
        with patch.object(p, "role_pair", return_value=role), patch.object(
            p, "verify_descriptors"
        ):
            self.assertEqual(
                p.validate(
                    "f" * 40,
                    "dot7-a2-example",
                    recipe,
                    upstream,
                    maintained,
                    receipt,
                    meta,
                ),
                receipt,
            )
            for bad in (
                {"containerimage.digest": dig("4")},
                {**meta, "containerimage.config.digest": dig("5")},
            ):
                with self.assertRaises(ValueError):
                    p.validate(
                        "f" * 40,
                        "dot7-a2-example",
                        recipe,
                        upstream,
                        maintained,
                        receipt,
                        bad,
                    )
            with self.assertRaises(ValueError):
                p.validate(
                    "e" * 40,
                    "dot7-a2-example",
                    recipe,
                    upstream,
                    maintained,
                    receipt,
                    meta,
                )
        with patch.object(p, "role_pair", return_value={}):
            with self.assertRaises(ValueError):
                p.validate(
                    "f" * 40,
                    "dot7-a2-example",
                    recipe,
                    upstream,
                    maintained,
                    receipt,
                    meta,
                )

    def test_exact_maintenance_scope(self):
        before = {
            "files": {"mailpit": "official"},
            "config": {},
            "packages": {**{k: v[0] for k, v in p.FIXED.items()}, "other": "1"},
        }
        after = {
            **before,
            "packages": {**{k: v[1] for k, v in p.FIXED.items()}, "other": "1"},
        }
        with patch.object(p, "physical_role", side_effect=[before, after]):
            self.assertEqual(
                p.role_pair({}, {}), {"upstream": before, "maintained": after}
            )
        for bad in (
            {**after, "files": {"mailpit": "changed"}},
            {**after, "packages": {**after["packages"], "other": "2"}},
            {**after, "packages": {**after["packages"], "ssl_client": "1.38.0-r12"}},
        ):
            with patch.object(p, "physical_role", side_effect=[before, bad]):
                with self.assertRaises(ValueError):
                    p.role_pair({}, {})

    def test_protocol_execution_binds_actual_image_and_cleanup(self):
        dig = lambda x: "sha256:" + x * 64
        scope, rev = "dot7-a2-example", "f" * 40
        maintained = {
            "ref": "shopmate-ai-mailpit-acceptance:" + scope,
            "id": dig("1"),
            "selectedManifest": dig("2"),
            "configDigest": dig("3"),
            "descriptorRoot": dig("1"),
            "orderedDiffIDs": [dig("a")],
        }
        status = {
            "containerId": "a" * 64,
            "imageID": dig("1"),
            "configDigest": dig("3"),
            "orderedDiffIDs": [dig("a")],
        }
        receipt = {
            "revision": rev,
            "scope": scope,
            "project": "shopmate-external-" + scope,
            "mailpitImage": maintained["ref"],
            "composeUp": [
                "docker",
                "compose",
                "-p",
                "shopmate-external-" + scope,
                "-f",
                p.COMPOSE,
                "up",
                "-d",
                "--no-build",
                "--pull",
                "never",
            ],
            "before": status,
            "after": status,
            "actualProtocolTestExit": 0,
            "smtpVerified": True,
            "s3Verified": True,
            "remainingOwnContainers": 0,
            "protocolEvidenceSHA256": "b" * 64,
        }
        self.assertEqual(
            p.validate_execution(rev, scope, maintained, receipt, "b" * 64), receipt
        )
        for bad in (
            {**receipt, "after": {**status, "imageID": dig("9")}},
            {**receipt, "remainingOwnContainers": 1},
            {**receipt, "smtpVerified": False},
            {**receipt, "composeUp": receipt["composeUp"][:-3]},
            {**receipt, "actualProtocolTestExit": 1},
        ):
            with self.assertRaises(ValueError):
                p.validate_execution(rev, scope, maintained, bad, "b" * 64)


if __name__ == "__main__":
    unittest.main()
