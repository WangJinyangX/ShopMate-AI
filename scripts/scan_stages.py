"""Collect known-advisory and package evidence from this one scoped candidate.
No attack probes, no secrets, no unscoped Docker socket.
"""

from pathlib import Path
from collections import Counter
from stage_execution import require_local_slot
import stage_inputs
import protocol_helpers
from stage_scan_schema import (
    normalize_packages,
    normalize_scoped_npm,
    normalize_maven_artifact_names,
)
from importlib.util import spec_from_file_location, module_from_spec

_build_spec = spec_from_file_location(
    "frozen_build", Path(__file__).with_name("build_stages.py")
)
_build = module_from_spec(_build_spec)
_build_spec.loader.exec_module(_build)
inspect, capture = _build.inspect, _build.capture
from datetime import datetime, timezone
import argparse, hashlib, json, subprocess, re

# The reviewed scanner can run as a non-root user without a home directory.
# Bind the one private project cache outside /root and use the official
# Trivy global --cache-dir option for every CLI action.
TRIVY_CACHE_DIRECTORY = "/trivy-cache"


def cache_mount(cache_path):
    return f"type=bind,source={cache_path},target={TRIVY_CACHE_DIRECTORY}"


def trivy_command(scanner, cache, *docker_options):
    return [
        "docker",
        "run",
        "--rm",
        "--pull",
        "never",
        *docker_options,
        "--mount",
        cache,
        scanner["ref"],
        "--cache-dir",
        TRIVY_CACHE_DIRECTORY,
    ]


def run(*a, **kwargs):
    return subprocess.run(list(a), check=True, **kwargs)


def get(*a):
    return subprocess.check_output(a).decode("utf-8").strip()


def write(p, obj):
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_image(ref):
    return inspect(ref)


def properties(row):
    return {p["name"]: p["value"] for p in row.get("properties", [])}


def findings(report, sbom, src, consumers):
    meta = report.get("Metadata") or {}
    if (
        meta.get("ImageID") != src["configDigest"]
        or list(meta.get("DiffIDs") or ()) != src["orderedDiffIDs"]
    ):
        raise ValueError(
            "Trivy raw report not bound to actual selected configuration/layers"
        )
    if not meta.get("OS", {}).get("Family") or not meta.get("OS", {}).get("Name"):
        raise ValueError("Missing OS identification for expected OS-bearing object")
    results = report.get("Results")
    if not isinstance(results, list):
        raise ValueError("Missing actual package scan results")
    report, _ = normalize_packages(report, sbom)
    sbom, _ = normalize_scoped_npm(report, sbom)
    sbom, _ = normalize_maven_artifact_names(report, sbom)
    results = report["Results"]
    os_packages = {
        (v["Name"], v["Version"])
        for r in results
        if r.get("Target") and r.get("Class") == "os-pkgs"
        for v in (r.get("Packages") or [])
    }
    language_packages = {
        (v["Name"], v["Version"])
        for r in results
        if r.get("Target") and r.get("Class") == "lang-pkgs"
        for v in (r.get("Packages") or [])
    }
    if not os_packages:
        raise ValueError("Missing actual OS package inventory")
    if (
        any(
            x in consumers
            for x in ("api:stage", "api:final", "web:stage", "edge:final", "edge:stage")
        )
        and not language_packages
    ):
        raise ValueError("Missing actual expected application-language inventory")
    prop = properties(sbom.get("metadata", {}).get("component", {}))
    if prop.get("aquasecurity:trivy:ImageID") != src["configDigest"]:
        raise ValueError("SBOM not bound to actual selected configuration")
    diff_ids = [
        r["value"]
        for r in sbom["metadata"]["component"].get("properties", [])
        if r["name"] == "aquasecurity:trivy:DiffID"
    ]
    if Counter(diff_ids) != Counter(src["orderedDiffIDs"]):
        raise ValueError("SBOM layer inventory differs from exact raw ordered layers")
    sbom_pkgs = {(c.get("name"), c.get("version")) for c in sbom.get("components", [])}
    if not os_packages | language_packages <= sbom_pkgs:
        raise ValueError("Actual package inventory differs from SBOM")
    counts = {k: 0 for k in ["UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"]}
    counts["Secrets"] = sum(len(row.get("Secrets") or []) for row in results)
    for row in results:
        for v in row.get("Vulnerabilities") or []:
            counts[v["Severity"].upper()] += 1
    return counts, {
        "OS": meta["OS"],
        "osPackages": len(os_packages),
        "languagePackages": len(language_packages),
        "sbomComponents": len(sbom_pkgs),
    }


def database_state(scanner, cache):
    # Only these four paths in a fresh, project-owned scanner cache; never display secrets.
    args = [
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
    ]
    prep = f"cd {TRIVY_CACHE_DIRECTORY} && sha256sum db/trivy.db db/metadata.json java-db/trivy-java.db java-db/metadata.json"
    hashes = get(*args, "-c", prep).splitlines()
    if len(hashes) != 4 or any(
        not re.fullmatch(r"[0-9a-f]{64}  (?:db|java-db)/[a-z.-]+", x) for x in hashes
    ):
        raise ValueError("Unverified advisory database snapshot")
    result = {"hashes": hashes}
    for label, version in [("db", 2), ("java-db", 1)]:
        meta = json.loads(
            get(*args, "-c", f"cat {TRIVY_CACHE_DIRECTORY}/{label}/metadata.json")
        )
        if meta.get("Version") != version:
            raise ValueError("Unexpected advisory database schema")
        expires = datetime.fromisoformat(meta["NextUpdate"].replace("Z", "+00:00"))
        if expires <= datetime.now(timezone.utc):
            raise ValueError("Outdated advisory database")
        result[label] = meta
    return result


def stage_scan_timeout(consumers):
    # The real Go compiler stage also carries all verified module source archives.
    # Allow sufficient time without dropping any vulnerability or secret scanner.
    return ["--timeout", "25m"] if "edge:stage" in consumers else []


def scan_one(src, consumers, scanner, cache, out, go_base=None):
    folder = out / src["id"].replace(":", "-")
    folder.mkdir()
    manifest = {
        "image": src,
        "consumers": consumers,
        "scanner": scanner,
        "at": datetime.now(timezone.utc).isoformat(),
        "status": "not_completed",
    }
    try:
        ar = Path(src["archive"])
        if digest(ar) != src["archiveSha256"]:
            raise ValueError("Saved byte identity changed before scanning")
        manifest["archiveSha256"] = src["archiveSha256"]
        cmd = trivy_command(
            scanner,
            cache,
            "--network",
            "none",
            "--label",
            "shopmate.dot7=stage-scan",
            "--mount",
            f"type=bind,source={ar.parent.resolve()},target=/input,readonly",
            "--mount",
            f"type=bind,source={folder.resolve()},target=/reports",
        )
        base = [
            "image",
            *stage_scan_timeout(consumers),
            "--input",
            "/input/" + ar.name,
            "--offline-scan",
            "--skip-db-update",
            "--skip-java-db-update",
        ]
        run(
            *cmd,
            *base,
            "--scanners",
            "vuln,secret",
            "--list-all-pkgs",
            "--severity",
            "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL",
            "--format",
            "json",
            "--output",
            "/reports/vuln.json",
        )
        run(
            *cmd,
            "convert",
            "--format",
            "cyclonedx",
            "--output",
            "/reports/sbom.cdx.json",
            "/reports/vuln.json",
        )
        original = json.loads((folder / "vuln.json").read_bytes())
        # Retain original hashes before any independent inventory or coverage
        # failure. An unmeasured scope is never an empty finding list.
        manifest["rawSha256"] = {
            n: digest(folder / n) for n in ("vuln.json", "sbom.cdx.json")
        }
        go_audit = folder / "go-stage-inputs" if "edge:stage" in consumers else None
        if go_audit is not None:
            if go_base is None:
                raise ValueError("Missing actual compiler base")

            def verify_inventory_images():
                for identity in (go_base, src):
                    now = read_image(identity["ref"])
                    if any(
                        now[key] != identity[key]
                        for key in ("id", "platformId", "platform", "orderedDiffIDs")
                    ):
                        raise ValueError("Compiler inventory image identity changed")

            verify_inventory_images()
            installed = stage_inputs.installed(
                src["ref"], consumers, go_audit, go_base, src
            )
            verify_inventory_images()
        else:
            installed = stage_inputs.installed(src["ref"], consumers)
        if go_audit is not None:
            manifest["goInputReceiptSha256"] = digest(go_audit / "receipt.json")
        write(folder / "installed-inputs.json", installed)
        manifest["installedInputsSha256"] = digest(folder / "installed-inputs.json")
        original_sbom = json.loads((folder / "sbom.cdx.json").read_bytes())
        manifest["actualPackages"] = (
            stage_inputs.edge_image_scope(original, installed, original_sbom)
            if "edge:stage" in consumers
            else stage_inputs.check(original, installed, original_sbom)
        )
        manifest["counts"], manifest["coverage"] = findings(
            original,
            original_sbom,
            src,
            consumers,
        )
        manifest["status"] = (
            "image_measured_supplemental_required"
            if manifest["actualPackages"].get("supplementalRequiredCoordinates")
            else "measured"
        )
    except (
        subprocess.CalledProcessError,
        ValueError,
        OSError,
        RuntimeError,
        KeyError,
    ) as e:
        manifest["failureCategory"] = type(e).__name__
    finally:
        write(folder / "identity.json", manifest)
    return manifest


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--build-dir", type=Path, required=True)
    p.add_argument("--scanner-ref", required=True)
    p.add_argument("--scanner-config")
    p.add_argument("--cache-dir", type=Path, required=True)
    args = p.parse_args()
    d = args.build_dir.resolve()
    if not d.is_relative_to((Path.cwd() / ".local").resolve()):
        raise ValueError(
            "The formal local candidate must retain private originals in this project"
        )
    require_local_slot()
    lineage = json.loads((d / "built-lineage.json").read_bytes())
    scope = lineage["scope"]
    if lineage["revision"] != get("git", "rev-parse", "HEAD") or get(
        "git", "status", "--porcelain"
    ):
        raise ValueError("Current reviewed source differs from the candidate")
    if not re.fullmatch(r"(?:candidate-|dot7-a2-)[a-z0-9-]{2,28}", scope):
        raise ValueError("Invalid scope")
    out = d / "raw-stage-scans"
    out.mkdir()
    write(out / "copied-inputs.json", stage_inputs.copies(lineage))
    scanner_ref = args.scanner_ref
    scanner = read_image(scanner_ref)
    if re.fullmatch(r"sha256:[a-f0-9]{64}", scanner_ref):
        if scanner["id"] != scanner_ref or not re.fullmatch(
            r"sha256:[a-f0-9]{64}", args.scanner_config or ""
        ):
            raise ValueError(
                "The locally rebuilt reviewed scanner needs its exact original image and config digests"
            )
        scanner = capture(
            scanner, "reviewed-scanner", d, scanner_ref, args.scanner_config
        )
    elif re.fullmatch(r"[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}", scanner_ref):
        if not any(
            r.rsplit("@", 1)[-1] == scanner_ref.rsplit("@", 1)[-1]
            for r in scanner["repoDigests"]
        ):
            raise ValueError("Selected immutable scanner digest not locally verified")
        scanner = capture(
            scanner,
            "base-trivy-scanner",
            d,
            scanner_ref.split("@")[1],
            args.scanner_config,
        )
    else:
        raise ValueError("Use a selected immutable reviewed scanner image")
    cache_path = args.cache_dir.resolve()
    if not cache_path.is_relative_to((Path.cwd() / ".local").resolve()) or "," in str(
        cache_path
    ):
        raise ValueError(
            "A copy in the project private cache is required; do not share a writable database"
        )
    cache_path.mkdir(parents=True, exist_ok=True)
    cache = cache_mount(cache_path)
    try:
        # Only official scanner feeds, then run each image scanner offline with no Docker socket.
        cmd = trivy_command(scanner, cache)
        try:
            dbs = database_state(scanner, cache)
        except (ValueError, subprocess.CalledProcessError, KeyError):
            run(*cmd, "image", "--download-db-only")
            run(*cmd, "image", "--download-java-db-only")
            dbs = database_state(scanner, cache)
        version = get(*cmd, "version", "--format", "json")
        write(out / "database-snapshot.json", dbs)
        write(out / "scanner.json", {"image": scanner, "version": json.loads(version)})
        uniq = {}

        def add(obj, label):
            now = read_image(obj["ref"])
            for key in ("id", "platformId", "platform", "orderedDiffIDs"):
                if now[key] != obj[key]:
                    raise ValueError("Image identity changed")
            entry = uniq.setdefault(
                obj["configDigest"], {"image": obj, "consumers": []}
            )
            entry["consumers"].append(label)

        bases = json.loads((d / "bases.json").read_bytes())
        for ref, img in bases.items():
            add(img, "original-base:" + ref)
        for service, row in lineage["services"].items():
            for stage in ("stage", "final"):
                add(row[stage], service + ":" + stage)
        add(scanner, "scanner-toolchain")
        # Preserve both actual immutable upstream helper inputs, and measure the
        # independently built, maintained Mailpit test role as a third subject.
        compose = Path.cwd() / protocol_helpers.COMPOSE
        recipe = Path.cwd() / protocol_helpers.RECIPE
        mailpit, s3mock = protocol_helpers.subjects(
            compose.read_text(encoding="utf8"), recipe.read_text(encoding="utf8")
        )
        for i, ref in enumerate((mailpit, s3mock)):
            if (
                subprocess.run(
                    ["docker", "image", "inspect", ref],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                != 0
            ):
                run("docker", "pull", "--platform", "linux/amd64", ref)
            base = capture(
                read_image(ref), "base-protocol-" + str(i + 1), d, ref.split("@")[1]
            )
            add(base, "protocol-test-sidecar:" + ref)
            if ref == mailpit:
                mailpit_base = base
        maintained = protocol_helpers.build(
            d, lineage, mailpit_base, read_image, capture
        )
        add(maintained, protocol_helpers.DERIVED)
        rows = []
        for item in uniq.values():
            result = scan_one(
                item["image"],
                item["consumers"],
                scanner,
                cache,
                out,
                (
                    bases[lineage["services"]["edge"]["stageBase"]]
                    if "edge:stage" in item["consumers"]
                    else None
                ),
            )
            rows.append(result)
            write(out / "index.json", rows)
        write(out / "database-end.json", database_state(scanner, cache))
        if json.loads((out / "database-end.json").read_bytes()) != dbs:
            raise ValueError("Advisory database changed during the candidate scan")
        if any(r["status"] != "measured" or sum(r["counts"].values()) for r in rows):
            raise SystemExit("Reports require triage; not cleared")
    finally:
        # Retain this dedicated cache and original reports until independent sign-off.
        write(
            out / "cache-receipt.json", {"ownedCache": str(cache_path), "scope": scope}
        )


if __name__ == "__main__":
    main()
