"""Inspect every distributed Docker save layer, including files hidden in later layers."""

import gzip
import hashlib
import io
import json
import re
import tarfile
from pathlib import PurePosixPath

SHA = re.compile(r"sha256:[0-9a-f]{64}")
HISTORY_PREFIXES = ("usr/local/lib/node_modules/", "opt/yarn-")
LICENSE = re.compile(r"(^|[._-])(licen[cs]e|notices?|copying|copyright)([._-]|$)", re.I)


class HashedReader:
    def __init__(self, source):
        self.source = source
        self.digest = hashlib.sha256()

    def read(self, size=-1):
        data = self.source.read(size)
        self.digest.update(data)
        return data


def normalized(path):
    while path.startswith("./"):
        path = path[2:]
    if path.startswith("/") or ".." in PurePosixPath(path).parts or "\\" in path:
        raise ValueError("Unsafe image archive member path")
    return path.rstrip("/")


def get_regular(archive, name, max_size=None):
    entry = archive.getmember(name)
    if not entry.isfile() or (max_size is not None and entry.size > max_size):
        raise ValueError("Unexpected archive member type or size")
    return archive.extractfile(entry)


def inspect_layer(source, expected_digest, notices_archive):
    magic = source.read(4)
    source.seek(0)
    if magic.startswith(b"\x1f\x8b"):
        payload = gzip.GzipFile(fileobj=source)
    elif magic == b"\x28\xb5\x2f\xfd":
        raise ValueError("Unsupported compressed image layer: zstd")
    else:
        payload = source
    reader = HashedReader(payload)
    apk_databases = []
    tool_packages = []
    notice_count = 0
    seen_metadata = set()
    with tarfile.open(fileobj=reader, mode="r|") as layer:
        for item in layer:
            path = normalized(item.name)
            name = PurePosixPath(path).name
            apk_database = path == "lib/apk/db/installed"
            tool_metadata = path.startswith(HISTORY_PREFIXES) and (
                name == "package.json" or LICENSE.search(name)
            )
            if not apk_database and not tool_metadata:
                continue
            if item.isdir():
                continue
            if (
                path in seen_metadata
                or not item.isfile()
                or item.size > 16 * 1024 * 1024
            ):
                raise ValueError("Ambiguous or unreadable historical package metadata")
            seen_metadata.add(path)
            contents = layer.extractfile(item)
            if apk_database:
                apk_databases.append(contents.read().decode("utf-8"))
                continue
            if name == "package.json":
                data = contents.read()
                package = json.loads(data)
                # Packages may contain test fixtures with no name or version.
                if (
                    isinstance(package, dict)
                    and package.get("name")
                    and package.get("version")
                ):
                    tool_packages.append(
                        {"name": package["name"], "version": package["version"]}
                    )
                contents = io.BytesIO(data)
            output = tarfile.TarInfo(
                f"{expected_digest.removeprefix('sha256:')}/{path}"
            )
            output.size = item.size
            output.mode = 0o644
            notices_archive.addfile(output, contents)
            notice_count += 1
    while reader.read(1024 * 1024):
        pass
    if "sha256:" + reader.digest.hexdigest() != expected_digest:
        raise ValueError(
            "Uncompressed layer digest differs from the tested image configuration"
        )
    if payload is not source:
        payload.close()
    return apk_databases, tool_packages, notice_count


def verified_descriptor(archive, descriptor):
    digest = descriptor["digest"]
    if not SHA.fullmatch(digest):
        raise ValueError("Unsupported image descriptor digest")
    member = f"blobs/sha256/{digest[7:]}"
    data = get_regular(archive, member, 16 * 1024 * 1024).read()
    if (
        len(data) != descriptor["size"]
        or "sha256:" + hashlib.sha256(data).hexdigest() != digest
    ):
        raise ValueError("Saved descriptor content does not match its identity")
    return json.loads(data)


def config_aliases(outer, index, expected):
    manifest_types = {
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    }
    index_types = {
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
    }
    result = {}
    for item in index.get("manifests", ()):
        image_id = item["digest"]
        if image_id not in expected:
            continue
        doc = verified_descriptor(outer, item)
        if item["mediaType"] in index_types:
            children = [
                v
                for v in doc["manifests"]
                if v.get("platform", {}).get("os") == "linux"
                and v.get("platform", {}).get("architecture") == "amd64"
            ]
            if len(children) != 1 or children[0]["mediaType"] not in manifest_types:
                raise ValueError("Expected one linux/amd64 runtime manifest")
            doc = verified_descriptor(outer, children[0])
        elif item["mediaType"] not in manifest_types:
            raise ValueError("Unsupported runtime manifest type")
        config = doc["config"]["digest"]
        if not SHA.fullmatch(config) or config in result:
            raise ValueError("Ambiguous runtime configuration")
        result[config] = (image_id, [v["digest"] for v in doc["layers"]])
    return result


def inspect_images(archive_path, expected_images, notice_path):
    snapshots, identities, details = {}, {}, {}
    with tarfile.open(archive_path, mode="r:") as outer, tarfile.open(
        notice_path, mode="w:gz"
    ) as historical:
        names = outer.getnames()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate saved image member")
        index = (
            json.load(get_regular(outer, "index.json", 1024 * 1024))
            if "index.json" in names
            else {}
        )
        aliases = config_aliases(outer, index, expected_images)
        manifest = json.load(get_regular(outer, "manifest.json", 1024 * 1024))
        if len(manifest) != len(expected_images):
            raise ValueError("Unexpected saved image count")
        for image in manifest:
            contents = get_regular(
                outer, normalized(image["Config"]), 16 * 1024 * 1024
            ).read()
            identity = "sha256:" + hashlib.sha256(contents).hexdigest()
            config_digest = identity
            if config_digest in aliases:
                identity, packed_layers = aliases[config_digest]
                if [f"blobs/sha256/{v[7:]}" for v in packed_layers] != image[
                    "Layers"
                ] or not all(SHA.fullmatch(v) for v in packed_layers):
                    raise ValueError(
                        "Saved image layer descriptors differ from the runtime manifest"
                    )
            if identity not in expected_images or identity in identities:
                raise ValueError(
                    "Archive configuration is not one of the tested images"
                )
            config = json.loads(contents)
            diff_ids = config["rootfs"]["diff_ids"]
            layers = image["Layers"]
            if (
                config.get("os") != "linux"
                or config.get("architecture") != "amd64"
                or config["rootfs"]["type"] != "layers"
                or not diff_ids
                or len(diff_ids) != len(layers)
                or diff_ids != expected_images[identity]
                or not all(SHA.fullmatch(key) for key in diff_ids)
            ):
                raise ValueError("Unexpected layer chain")
            identities[identity] = diff_ids
            for digest, member in zip(diff_ids, layers, strict=True):
                if digest in snapshots:
                    if details[digest]["member"] != member:
                        raise ValueError("Ambiguous saved image layer")
                    continue
                with get_regular(outer, normalized(member)) as stream:
                    dbs, packages, count = inspect_layer(stream, digest, historical)
                snapshots[digest] = dbs
                details[digest] = {
                    "member": member,
                    "toolPackages": packages,
                    "toolNotices": count,
                }
    if set(identities) != set(expected_images):
        raise ValueError("Missing tested image")
    for chain in identities.values():
        if not any(snapshots[digest] for digest in chain):
            raise ValueError("No Alpine package inventory in a tested image")
    return identities, snapshots, details


def write_runtime_archive(source_path, target_path, tags):
    """Keep only the reviewed runtime manifests, config and exact layer bytes.

    Docker save may include other descriptors such as attestations even with
    --platform. These raw build records are not part of the application.
    """
    if not tags or len(set(tags)) != len(tags):
        raise ValueError("Missing or duplicate approved image tags")
    with tarfile.open(source_path, "r:") as source, tarfile.open(
        target_path, "x:"
    ) as target:
        images = json.load(get_regular(source, "manifest.json", 1024 * 1024))
        selected = set()
        seen = set()
        final = []
        for img in images:
            matching = [t for t in tags if t in img["RepoTags"]]
            if len(matching) != 1 or matching[0] in selected:
                raise ValueError("Unexpected runtime archive tag")
            selected.add(matching[0])
            final.append(
                {
                    "Config": img["Config"],
                    "RepoTags": [matching[0]],
                    "Layers": img["Layers"],
                }
            )
            for name in [img["Config"], *img["Layers"]]:
                name = normalized(name)
                if name in seen:
                    continue
                seen.add(name)
                member = source.getmember(name)
                with get_regular(source, name) as stream:
                    fresh = tarfile.TarInfo(name)
                    fresh.mode, fresh.size = 0o644, member.size
                    target.addfile(fresh, stream)
        if selected != set(tags):
            raise ValueError("Missing runtime tag")
        body = json.dumps(final, separators=(",", ":")).encode()
        info = tarfile.TarInfo("manifest.json")
        info.mode, info.size = 0o644, len(body)
        target.addfile(info, io.BytesIO(body))
