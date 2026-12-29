"""Bind a local Docker save to the selected platform and known BuildKit/registry identity.

Uses only a project's own approved candidate archive; no network or Docker action.
"""

from pathlib import Path, PurePosixPath
import hashlib, gzip, json, re, tarfile, io

SHA = re.compile(r"sha256:[0-9a-f]{64}")
MANIFESTS = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
INDEXES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def path_for(d):
    if not SHA.fullmatch(d):
        raise ValueError("Unrecognized digest")
    return "blobs/sha256/" + d[7:]


def regular(ar, p, limit=None):
    if p.startswith("/") or "\\" in p or ".." in PurePosixPath(p).parts:
        raise ValueError("Invalid archive path")
    m = ar.getmember(p)
    if not m.isfile() or (limit is not None and m.size > limit):
        raise ValueError("Invalid archive member")
    return ar.extractfile(m)


def document(ar, desc):
    p = path_for(desc["digest"])
    with regular(ar, p, 16 * 1024 * 1024) as f:
        data = f.read()
    if len(data) != desc["size"] or digest(data) != desc["digest"]:
        raise ValueError("Descriptor bytes do not match digest/size")
    return json.loads(data)


def file_hash(stream):
    return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def raw_and_layer(ar, p, expected):
    with regular(ar, p) as f:
        compressed = file_hash(f)
        if p.startswith("blobs/sha256/") and p != path_for(compressed):
            raise ValueError("Compressed layer blob mismatch")
        f.seek(0)
        magic = f.read(4)
        f.seek(0)
        if magic[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=f) as g:
                actual = file_hash(g)
        elif magic == b"\x28\xb5\x2f\xfd":
            raise ValueError("Unsupported zstd layer; require verified decoder")
        else:
            actual = file_hash(f)
    if actual != expected:
        raise ValueError("Layer differs from exact ordered diff ID")
    return compressed


def selected(desc):
    p = desc.get("platform")
    return not p or (p.get("os") == "linux" and p.get("architecture") == "amd64")


def explicitly_not_local(desc):
    p = desc.get("platform") or {}
    return (
        p.get("os") in {"linux", "windows", "darwin", "freebsd"}
        and p.get("architecture")
        and not selected(desc)
    ) or (
        desc.get("annotations", {}).get("vnd.docker.reference.type")
        == "attestation-manifest"
        and p == {"os": "unknown", "architecture": "unknown"}
    )


def bind(archive, local, root=None, expected_config=None):
    with tarfile.open(archive, "r:") as ar:
        members = [m.name for m in ar.getmembers() if m.isfile()]
        if len(members) != len(set(members)):
            raise ValueError("Duplicate archive member")
        rows = json.load(regular(ar, "manifest.json", 1024 * 1024))
        if len(rows) != 1:
            raise ValueError("Exactly one saved local runtime required")
        row = rows[0]
        config = regular(ar, row["Config"], 16 * 1024 * 1024).read()
        cfg = digest(config)
        doc = json.loads(config)
        diff = doc["rootfs"]["diff_ids"]
        if (
            doc["os"] != "linux"
            or doc["architecture"] != "amd64"
            or doc["rootfs"]["type"] != "layers"
            or not diff
            or diff != local["orderedDiffIDs"]
            or len(diff) != len(row["Layers"])
            or not all(SHA.fullmatch(x) for x in diff)
        ):
            raise ValueError("Wrong selected configuration and ordered layer chain")
        if expected_config and cfg != expected_config:
            raise ValueError("BuildKit configuration mismatch")
        index = (
            json.load(regular(ar, "index.json", 1024 * 1024))
            if "index.json" in members
            else {}
        )
        paths = []
        skipped = []

        def walk(desc, ancestors=()):
            d = desc["digest"]
            p = path_for(d)
            if d in ancestors:
                raise ValueError("Descriptor cycle")
            if explicitly_not_local(desc):
                if p not in members:
                    skipped.append(d)
                return
            if not selected(desc):
                raise ValueError("Unclassified nonruntime descriptor")
            typ = desc.get("mediaType")
            node = document(ar, desc)
            current = (*ancestors, d)
            if typ in INDEXES:
                for x in node["manifests"]:
                    walk(x, current)
            elif typ in MANIFESTS:
                if node.get("config", {}).get("digest") != cfg:
                    raise ValueError("Ambiguous local target configuration")
                actual_config = document(ar, node["config"])
                if actual_config != doc:
                    raise ValueError("Local configuration payload mismatch")
                layers = node["layers"]
                if [path_for(x["digest"]) for x in layers] != row["Layers"]:
                    raise ValueError("Selected manifest layer paths mismatch")
                for x in layers:
                    if ar.getmember(path_for(x["digest"])).size != x["size"]:
                        raise ValueError("Selected manifest layer size mismatch")
                paths.append(current)
            else:
                raise ValueError("Unsupported selected descriptor media type")

        for desc in index.get("manifests", []):
            walk(desc)
        if len(paths) > 1:
            raise ValueError("Ambiguous selected runtime ancestry")
        path = paths[0] if paths else ()
        local_id = local["id"]
        platform_id = local.get("platformId")
        # Classic image store must give true selected config, not an unrelated tag.
        if local_id == cfg:
            if platform_id != cfg:
                raise ValueError("Classic selected platform identity mismatch")
            if root and root not in path and not expected_config:
                # Pull records independently bind an immutable registry reference
                # only when the image store exposes selected actual config. The
                # raw ancestry itself must still be available for OCI-root-only
                # BuildKit metadata.
                raise ValueError(
                    "Root descriptor unavailable without authoritative configuration"
                )
        else:
            if not path or local_id not in path or platform_id not in {path[-1], cfg}:
                raise ValueError("Containerd identity/selected platform mismatch")
            if root and root not in path:
                raise ValueError("Exact root not in saved runtime ancestry")
        layer_hashes = [
            raw_and_layer(ar, p, d) for p, d in zip(row["Layers"], diff, strict=True)
        ]
        return {
            "configDigest": cfg,
            "selectedManifest": path[-1] if path else None,
            "savedAncestry": list(path),
            "absentOtherPlatformOrAttestation": skipped,
            "orderedDiffIDs": diff,
            "orderedPackedLayers": layer_hashes,
        }
