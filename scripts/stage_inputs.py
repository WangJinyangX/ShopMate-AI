"""Verify actual installed packages and copied bytes from the selected stage.

This does not execute an application image. The stopped inspection container is
owned by the caller's candidate window and exposes no host mount or network.
"""

from contextlib import contextmanager
import hashlib
import json
from pathlib import PurePosixPath
import re
import subprocess
import tarfile
from urllib.parse import unquote
from stage_scan_schema import verified_go_case_coverage


@contextmanager
def inspect_only(ref, identity=None):
    cid = subprocess.check_output(
        [
            "docker",
            "create",
            "--pull",
            "never",
            "--platform",
            "linux/amd64",
            "--network",
            "none",
            "--label",
            "shopmate.stage-input=inspection",
            "--entrypoint",
            "/bin/true",
            ref,
        ],
        text=True,
    ).strip()
    if not re.fullmatch("[a-f0-9]{64}", cid):
        raise ValueError("Unexpected inspection container identity")
    try:
        if identity is not None:
            actual = subprocess.check_output(
                ["docker", "container", "inspect", "--format", "{{.Image}}", cid],
                text=True,
            ).strip()
            if actual not in {
                identity["id"],
                identity["platformId"],
                identity["configDigest"],
            }:
                raise ValueError("Inspection container is not the selected image")
        yield cid
    finally:
        subprocess.run(
            ["docker", "rm", "-v", cid], check=True, stdout=subprocess.DEVNULL
        )


def stream(cid, path, visitor):
    with subprocess.Popen(
        ["docker", "cp", cid + ":" + path, "-"], stdout=subprocess.PIPE
    ) as cp:
        with tarfile.open(fileobj=cp.stdout, mode="r|*") as tf:
            for e in tf:
                pp = PurePosixPath(e.name)
                if pp.is_absolute() or ".." in pp.parts or not pp.parts:
                    raise ValueError("Invalid installed-path archive")
                visitor(pp, e, tf)
        cp.stdout.close()
        if cp.wait() != 0:
            raise ValueError("Stage inventory was not readable")


def package_manifest(parts):
    if not parts or parts[-1] != "package.json":
        return False
    rel = list(parts[:-1])
    i = max((i for i, v in enumerate(rel) if v == "node_modules"), default=-1)
    if i == -1:
        return False
    tail = rel[i + 1 :]
    return bool(tail) and (
        (len(tail) == 1 and not tail[0].startswith((".", "@")))
        or (len(tail) == 2 and tail[0].startswith("@"))
    )


def npm_inventory(cid, path):
    rows = {}

    def visit(pp, e, tf):
        if not e.isfile() or not package_manifest(pp.parts):
            return
        if e.size > 4 * 1024 * 1024:
            raise ValueError("Unexpected dependency manifest size")
        content = tf.extractfile(e).read()
        data = json.loads(content)
        if not all(
            isinstance(data.get(k), str) and data[k].strip()
            for k in ("name", "version")
        ):
            raise ValueError("Missing installed npm package identity")
        key = "/".join(pp.parts)
        if key in rows:
            raise ValueError("Duplicate package manifest")
        rows[key] = {
            "kind": "npm",
            "name": data["name"],
            "version": data["version"],
            "manifestSha256": hashlib.sha256(content).hexdigest(),
        }

    stream(cid, path, visit)
    if not rows:
        raise ValueError("Missing installed npm tree")
    return rows


def go_buildinfo(cid, path):
    result = {}

    def visit(pp, e, tf):
        if not e.isfile():
            return
        if e.size > 1024 * 1024 or result:
            raise ValueError("Unexpected Go build metadata")
        raw = tf.extractfile(e).read()
        content = raw.decode("utf8")
        match = re.search(r": go([0-9]+\.[0-9]+\.[0-9]+)", content)
        if not match:
            raise ValueError("Missing Go compiler version")
        result["stdlib"] = {
            "kind": "golang",
            "name": "stdlib",
            "version": "v" + match[1],
            "manifestSha256": hashlib.sha256(raw).hexdigest(),
        }
        for line in content.splitlines():
            words = line.split()
            if words[:1] == ["=>"]:
                raise ValueError("Unreviewed linked Go module replacement")
            if words[:1] == ["dep"] and len(words) >= 3:
                if words[1] in result:
                    raise ValueError("Duplicate linked Go module identity")
                result[words[1]] = {
                    "kind": "golang",
                    "name": words[1],
                    "version": words[2],
                    "manifestSha256": hashlib.sha256(raw).hexdigest(),
                }

    stream(cid, path, visit)
    if len(result) < 3:
        raise ValueError("Incomplete linked Go modules")
    return result


def go_stage_packages(receipt):
    """Keep the complete physical Go input roster, including required supplemental scope."""
    result = {
        "go-input:"
        + row["name"]
        + "@"
        + row["version"]: {
            "kind": row["kind"],
            "name": row["name"],
            "version": row["version"],
            "manifestSha256": row["manifestSha256"],
            "sourceArchive": row["sourceArchive"],
            "selected": row["selected"],
            "extracted": row["extracted"],
            "linked": row["linked"],
        }
        for row in receipt["roles"]
    }
    for row in receipt["compilerVendor"]:
        result["go-vendor:" + row["name"] + "@" + row["version"]] = {
            "kind": "golang",
            "name": row["name"],
            "version": row["version"],
            "scope": "actual-compiler-vendor-source",
            "manifests": row["manifests"],
        }
    result["go-vendor:toolchain@" + "v" + receipt["toolchain"]["GOVERSION"][2:]] = {
        "kind": "golang",
        "name": "toolchain",
        "version": "v" + receipt["toolchain"]["GOVERSION"][2:],
        "scope": "actual-compiler-toolchain",
    }
    return result


def installed(ref, consumers, go_audit_dir=None, go_base=None, go_stage=None):
    result = {}
    if "edge:stage" in consumers and (
        go_base is None or go_stage is None or go_stage["ref"] != ref
    ):
        raise ValueError("Actual Go compiler base and stage identity are required")
    with inspect_only(ref, go_stage) as cid:
        if any(x in consumers for x in ("api:stage", "api:final")):
            result.update(npm_inventory(cid, "/app/backend/node_modules"))
        if "web:stage" in consumers:
            result.update(npm_inventory(cid, "/app/frontend/node_modules"))
        if "edge:stage" in consumers:
            from edge_go_inputs import GoEvidenceError, capture, validate

            if go_audit_dir is None:
                raise ValueError(
                    "Original actual Go input/cache evidence is required for the build stage"
                )
            linked = go_buildinfo(cid, "/out/build-info.txt")
            result.update(linked)
            try:
                with inspect_only(go_base["ref"], go_base) as base_cid:
                    capture(cid, stream, go_audit_dir, go_base, go_stage, base_cid)
                receipt = validate(go_audit_dir, linked, go_base, go_stage)
            except GoEvidenceError as exc:
                if go_audit_dir.is_dir():
                    (go_audit_dir / "validation-failure.json").write_text(
                        json.dumps({"status": "unresolved", "fixedReason": str(exc)})
                        + "\n",
                        encoding="utf-8",
                    )
                raise
            (go_audit_dir / "receipt.json").write_text(
                json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )
            result.update(go_stage_packages(receipt))
        if "edge:final" in consumers:
            result.update(go_buildinfo(cid, "/usr/share/caddy/build-info.txt"))
    return result


def actual_packages(report):
    result = set()
    for row in report.get("Results") or []:
        for pkg in row.get("Packages") or []:
            p = (pkg.get("Identifier") or pkg.get("PkgIdentifier") or {}).get(
                "PURL", ""
            )
            if not isinstance(p, str) or not p.startswith("pkg:") or "/" not in p:
                continue
            kind, value = unquote(p[4:]).split("/", 1)
            value = value.partition("?")[0].partition("#")[0]
            if "@" not in value:
                continue
            name, version = value.rsplit("@", 1)
            result.add((kind, name, version))
    return result


def check(report, inventory, sbom=None):
    need = {(p["kind"], p["name"], p["version"]) for p in inventory.values()}
    observed = actual_packages(report)
    if sbom is not None and need - observed:
        observed, _ = verified_go_case_coverage(
            report, sbom, inventory, actual_packages
        )
    missing = need - observed
    if missing:
        raise ValueError(
            "Scanner missed %d actual npm/Go package identities" % len(missing)
        )
    return {
        "requiredPackages": len(need),
        "requiredPackageListSha256": hashlib.sha256(
            json.dumps(sorted(need)).encode()
        ).hexdigest(),
    }


def edge_image_scope(report, inventory, sbom):
    """Separate observed image packages from physical inputs needing an official supplement."""
    linked = {
        k: v
        for k, v in inventory.items()
        if not k.startswith(("go-input:", "go-vendor:"))
    }
    if not linked or not any(k.startswith("go-input:") for k in inventory):
        raise ValueError("Missing actual linked and physical Go input inventory")
    linked_proof = check(report, linked, sbom)
    observed = actual_packages(report)
    required_linked = {(p["kind"], p["name"], p["version"]) for p in linked.values()}
    if required_linked - observed:
        observed, _ = verified_go_case_coverage(report, sbom, linked, actual_packages)
    all_required = {(p["kind"], p["name"], p["version"]) for p in inventory.values()}
    supplemental = sorted(all_required - observed)
    if not required_linked <= observed or any(
        k != "golang" for k, _, _ in supplemental
    ):
        raise ValueError("Unaccounted actual linked or non-Go inventory")
    return {
        "requiredPackages": len(all_required),
        "requiredPackageListSha256": hashlib.sha256(
            json.dumps(sorted(all_required)).encode()
        ).hexdigest(),
        "imageRequiredLinkedPackages": linked_proof,
        "actualRequiredCoordinatesObservedByImage": len(all_required & observed),
        "supplementalRequiredCoordinates": [list(x) for x in supplemental],
        "supplementalRequiredListSha256": hashlib.sha256(
            json.dumps(supplemental).encode()
        ).hexdigest(),
    }


COPIES = [
    ("api", "/usr/local/bin/node", "/usr/local/bin/node"),
    (
        "api",
        "/usr/local/bin/docker-entrypoint.sh",
        "/usr/local/bin/docker-entrypoint.sh",
    ),
    ("api", "/usr/local/LICENSE", "/usr/local/LICENSE"),
    ("api", "/app/backend/node_modules", "/app/backend/node_modules"),
    ("api", "/usr/bin/pdfinfo", "/usr/bin/pdfinfo"),
    ("api", "/usr/bin/pdftotext", "/usr/bin/pdftotext"),
    ("api", "/usr/bin/pdftoppm", "/usr/bin/pdftoppm"),
    ("api", "/tmp/poppler-utils.apk-info", "/app/licenses/poppler-utils.apk-info"),
    ("api", "/tmp/poppler-utils.SHA256SUMS", "/app/licenses/poppler-utils.SHA256SUMS"),
    ("web", "/app/frontend/dist", "/usr/share/nginx/html"),
    ("edge", "/out/caddy", "/usr/bin/caddy"),
    ("edge", "/out/licenses", "/usr/share/licenses/shopmate-edge"),
    ("edge", "/out/build-info.txt", "/usr/share/caddy/build-info.txt"),
    ("edge", "/out/modules.txt", "/usr/share/caddy/modules.txt"),
]


def file_inventory(cid, path):
    result = {}

    def visit(pp, e, tf):
        key = "/".join(pp.parts[1:]) or "."
        if key in result:
            raise ValueError("Duplicate archive path")
        if e.isfile():
            with tf.extractfile(e) as f:
                entry = ["file", e.size, hashlib.file_digest(f, "sha256").hexdigest()]
        elif e.issym():
            entry = ["symlink", e.linkname]
        elif e.isdir():
            return
        elif e.islnk():
            entry = ["hardlink", "/".join(PurePosixPath(e.linkname).parts[1:])]
        else:
            raise ValueError("Unexpected copied build output type")
        result[key] = entry

    stream(cid, path, visit)
    if not result:
        raise ValueError("Empty copied output inventory")
    return result


def verify_copy(source, destination, allow_additions=False):
    if not source or (not allow_additions and set(source) != set(destination)):
        raise ValueError("Copied artifact set differs")
    if any(destination.get(k) != v for k, v in source.items()):
        raise ValueError("Copied artifact content differs")
    return {
        "matchedFiles": len(source),
        "destinationFiles": len(destination),
        "inventorySha256": hashlib.sha256(
            json.dumps(source, sort_keys=True).encode()
        ).hexdigest(),
    }


def copies(lineage):
    results = []
    for service in ("api", "web", "edge"):
        inputs = lineage["services"][service]
        with inspect_only(inputs["stage"]["ref"]) as stage, inspect_only(
            inputs["final"]["ref"]
        ) as final:
            for group, src, dst in COPIES:
                if group != service:
                    continue
                # Nginx image adds the site's license/configuration independently; all build outputs must survive.
                proof = verify_copy(
                    file_inventory(stage, src),
                    file_inventory(final, dst),
                    allow_additions=(service == "web"),
                )
                results.append(
                    {
                        "service": service,
                        "from": src,
                        "to": dst,
                        "stageConfig": inputs["stage"]["configDigest"],
                        "finalConfig": inputs["final"]["configDigest"],
                        **proof,
                    }
                )
    return results
