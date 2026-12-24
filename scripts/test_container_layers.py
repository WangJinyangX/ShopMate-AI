import gzip
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from container_layers import inspect_images


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def make_tar(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as archive:
        for name, content in entries:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return output.getvalue()


def example(path, *, bad_layer=False, bad_config=False, duplicate=False, unsafe=False):
    def blob(data):
        name = "blobs/sha256/" + digest(data)[7:]
        entries.append((name, data))
        return name

    entries = []
    old = "P:sample\nV:1.0\nL:MIT\no:sample\nc:" + "1" * 40 + "\n"
    new = old.replace("V:1.0", "V:1.1")
    first = [
        ("lib/apk/db/installed", old.encode()),
        ("usr/local/lib/node_modules/npm/LICENSE", b"sample public notice"),
        (
            "usr/local/lib/node_modules/npm/package.json",
            b'{"name":"npm","version":"1"}',
        ),
    ]
    if unsafe:
        first.append(("../outside", b"x"))
    layers = [
        make_tar(first),
        make_tar(
            [
                ("lib/apk/db/installed", new.encode()),
                ("usr/local/lib/node_modules/.wh.npm", b""),
            ]
        ),
    ]
    diffs = [digest(x) for x in layers]
    cfg = encode(
        {
            "os": "linux",
            "architecture": "amd64",
            "rootfs": {"type": "layers", "diff_ids": diffs},
        }
    )
    config_name = blob(cfg)
    packed = [gzip.compress(x) for x in layers]
    if bad_layer:
        packed[0] = gzip.compress(make_tar([("unused", b"x")]))
    paths = [blob(x) for x in packed]
    desc = lambda b, mt: {"size": len(b), "digest": digest(b), "mediaType": mt}
    config_desc = desc(cfg, "application/vnd.oci.image.config.v1+json")
    if bad_config:
        config_desc["digest"] = "sha256:" + "0" * 64
    data = encode(
        {
            "config": config_desc,
            "layers": [
                desc(x, "application/vnd.oci.image.layer.v1.tar+gzip") for x in packed
            ],
        }
    )
    blob(data)
    image_manifest = desc(data, "application/vnd.oci.image.manifest.v1+json")
    image_manifest["platform"] = {"os": "linux", "architecture": "amd64"}
    index = encode({"manifests": [image_manifest]})
    blob(index)
    entries.append(
        (
            "index.json",
            encode(
                {"manifests": [desc(index, "application/vnd.oci.image.index.v1+json")]}
            ),
        )
    )
    entries.append(
        (
            "manifest.json",
            encode(
                [
                    {
                        "Config": config_name,
                        "Layers": paths,
                        "RepoTags": ["example:acceptance"],
                    }
                ]
            ),
        )
    )
    if duplicate:
        entries.append(entries[0])
    path.write_bytes(make_tar(entries))
    return digest(index), diffs


class ImageLayerTests(unittest.TestCase):
    def test_keeps_overwritten_os_inventory_and_hidden_tool_notices(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "tested.tar"
            notice = root / "notices.tgz"
            identity, layers = example(archive)
            ids, databases, details = inspect_images(
                archive, {identity: layers}, notice
            )
            self.assertEqual(ids[identity], layers)
            self.assertIn("V:1.0", databases[layers[0]][0])
            self.assertIn("V:1.1", databases[layers[1]][0])
            self.assertEqual(
                details[layers[0]]["toolPackages"], [{"name": "npm", "version": "1"}]
            )
            with tarfile.open(notice) as saved:
                name = layers[0][7:] + "/usr/local/lib/node_modules/npm/LICENSE"
                self.assertEqual(
                    saved.extractfile(name).read(), b"sample public notice"
                )

    def test_rejects_wrong_content_identity_and_unsafe_paths(self):
        for key in ("bad_layer", "bad_config", "duplicate", "unsafe"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                archive = root / "tested.tar"
                identity, layers = example(archive, **{key: True})
                with self.assertRaises(ValueError):
                    inspect_images(archive, {identity: layers}, root / "notices.tgz")

    def test_rejects_wrong_runtime_and_missing_image(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "tested.tar"
            identity, layers = example(archive)
            for expected in (
                {identity: list(reversed(layers))},
                {"sha256:" + "c" * 64: layers},
                {},
            ):
                with self.assertRaises(ValueError):
                    inspect_images(archive, expected, root / "notices.tgz")
