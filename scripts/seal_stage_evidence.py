"""Seal the actual local candidate stage reports. Public CI counts are not this archive."""

import argparse
import hashlib
import json
from pathlib import Path
import tarfile
import re
import subprocess

import scan_stages
import stage_inputs
import protocol_helpers
from reviewed_stage_scope import ReviewedStageScope, raw_occurrences


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def collect(root, revision, reviewed_scope_sha=None):
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Expected reviewed source identity")
    files = {}

    def note(path):
        p = root / path
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root):
            raise ValueError("Original evidence not present: " + path)
        h = sha(p)
        files[path] = {"sha256": h, "bytes": p.stat().st_size}
        return h

    def load(path):
        note(path)
        return json.loads((root / path).read_bytes())

    graph = load("built-lineage.json")
    plan = load("input-matrix.json")
    definition = load("bake.json")
    bake = load("bake-metadata.json")
    execution = load("execution-identity.json")
    from build_stages import (
        expected_bake_plan,
        validate_context_proof,
        verify_source_archive_counts,
    )

    if definition != expected_bake_plan(plan):
        raise ValueError("Original Bake definition differs from frozen context matrix")
    verify_source_archive_counts(root, execution)
    validate_context_proof(
        load("source-context-proof.json"), execution, files["bake.json"]["sha256"]
    )
    if (
        any(x["revision"] != revision for x in (graph, plan, execution))
        or graph["tree"] != plan["tree"]
    ):
        raise ValueError("Wrong candidate source")
    if set(graph["services"]) != {"api", "web", "edge"} or set(bake) != {
        s + "-" + t for s in graph["services"] for t in ("stage", "final")
    }:
        raise ValueError("Wrong installed stage graph")
    bases = load("bases.json")
    matrix = {}

    def require(label, identity):
        matrix[label] = identity["configDigest"]

    for ref, obj in bases.items():
        require("original-base:" + ref, obj)
    if set(bases) != {
        d[k] for d in graph["services"].values() for k in ("stageBase", "finalBase")
    }:
        raise ValueError("Missing scanned original base")
    for service, parts in graph["services"].items():
        for which in ("stage", "final"):
            obj = parts[which]
            if (
                obj["descriptorRoot"]
                != bake[service + "-" + which]["containerimage.digest"]
            ):
                raise ValueError("Scan subject not from original build")
            require(service + ":" + which, obj)
    scans = "raw-stage-scans/"
    runtime = load("runtime-binding.json")
    for role in ("api", "web", "edge"):
        output = graph["services"][role]["final"]
        if (
            runtime["images"][role]["configDigest"] != output["configDigest"]
            or runtime["images"][role]["orderedDiffIDs"] != output["orderedDiffIDs"]
        ):
            raise ValueError(
                "Reopened business runtime and original stage evidence differ"
            )
    if (
        runtime["sourceRevision"] != revision
        or runtime["promotionAllowed"] is not False
        or runtime["buildLineageSha256"] != files["built-lineage.json"]["sha256"]
    ):
        raise ValueError("Wrong runtime handoff")
    scanner = load(scans + "scanner.json")
    require("scanner-toolchain", scanner["image"])
    if load(scans + "database-snapshot.json") != load(scans + "database-end.json"):
        raise ValueError("The advisory database changed")
    load(scans + "cache-receipt.json")
    copied = load(scans + "copied-inputs.json")
    if len(copied) != len(stage_inputs.COPIES):
        raise ValueError("Missing copied-file handoff")
    for row in copied:
        group = row["service"]
        if (
            (group, row["from"], row["to"]) not in stage_inputs.COPIES
            or row["matchedFiles"] < 1
            or row["stageConfig"] != matrix[group + ":stage"]
            or row["finalConfig"] != matrix[group + ":final"]
        ):
            raise ValueError("Copied-file handoff bound to wrong build")
    if len({(r["service"], r["from"], r["to"]) for r in copied}) != len(
        stage_inputs.COPIES
    ):
        raise ValueError("Duplicate copy receipt")
    rows = load(scans + "index.json")
    reviewed = ReviewedStageScope(
        root,
        revision,
        graph["tree"],
        files[scans + "database-snapshot.json"]["sha256"],
        reviewed_scope_sha,
        note,
        load,
        graph,
        rows,
    )
    measurement_dispositions = []
    observed = {}
    helpers = {}
    maintained = None
    for row in rows:
        image = row["image"]
        if row["status"] not in (
            "measured",
            "image_measured_supplemental_required",
            "not_completed",
        ) or not re.fullmatch(r"sha256:[a-f0-9]{64}", image["id"]):
            raise ValueError("Unknown original stage measurement state")
        folder = scans + image["id"].replace(":", "-") + "/"
        if load(folder + "identity.json") != row:
            raise ValueError("Original per-stage scan receipt differs")
        if set(row["rawSha256"]) != {"vuln.json", "sbom.cdx.json"}:
            raise ValueError("Missing original scanner artifacts")
        for filename, h in row["rawSha256"].items():
            if (
                filename not in ("vuln.json", "sbom.cdx.json")
                or note(folder + filename) != h
            ):
                raise ValueError("Original scan bytes differ")
        report = json.loads((root / (folder + "vuln.json")).read_bytes())
        sbom = json.loads((root / (folder + "sbom.cdx.json")).read_bytes())
        if note(folder + "installed-inputs.json") != row["installedInputsSha256"]:
            raise ValueError("Original installed package inventory differs")
        packages = json.loads((root / (folder + "installed-inputs.json")).read_bytes())
        go_receipt = None
        if "edge:stage" in row["consumers"]:
            from edge_go_inputs import RAW_FILES, DERIVED_FILES, validate

            go_folder = folder + "go-stage-inputs/"
            for name in sorted(RAW_FILES | DERIVED_FILES):
                note(go_folder + name)
            receipt = load(go_folder + "receipt.json")
            go_receipt = receipt
            if files[go_folder + "receipt.json"]["sha256"] != row.get(
                "goInputReceiptSha256"
            ):
                raise ValueError("Actual Go input receipt differs from the stage")
            linked = {
                k: v
                for k, v in packages.items()
                if not k.startswith(("go-input:", "go-vendor:"))
            }
            edge = graph["services"]["edge"]
            if validate(
                root / go_folder, linked, bases[edge["stageBase"]], edge["stage"]
            ) != receipt or stage_inputs.go_stage_packages(receipt) != {
                k: v
                for k, v in packages.items()
                if k.startswith(("go-input:", "go-vendor:"))
            }:
                raise ValueError(
                    "Actual Go input closure/roles differ from original material"
                )
        elif "goInputReceiptSha256" in row:
            raise ValueError("Go input receipt attached to the wrong actual stage")
        expected_packages = (
            stage_inputs.edge_image_scope(report, packages, sbom)
            if "edge:stage" in row["consumers"]
            else stage_inputs.check(report, packages, sbom)
        )
        if expected_packages != row["actualPackages"]:
            raise ValueError("Incorrect measured package coverage")
        if row["status"] == "not_completed":
            # Only the separately reviewed immutable S3Mock unsupported OS is
            # considered by the reviewed scope gate. Raw physical binding and
            # counts are not a claim of OS measurement.
            from collections import Counter

            meta = report.get("Metadata") or {}
            component = sbom.get("metadata", {}).get("component", {})
            props = scan_stages.properties(component)
            sbom_diff = [
                p["value"]
                for p in component.get("properties", [])
                if p["name"] == "aquasecurity:trivy:DiffID"
            ]
            if (
                meta.get("ImageID") != image["configDigest"]
                or meta.get("DiffIDs") != image["orderedDiffIDs"]
                or props.get("aquasecurity:trivy:ImageID") != image["configDigest"]
                or Counter(sbom_diff) != Counter(image["orderedDiffIDs"])
                or row.get("counts") is not None
                or row.get("coverage") is not None
            ):
                raise ValueError("Unmeasured original report lacks physical binding")
            _, counts = raw_occurrences(report)
        else:
            counts, coverage = scan_stages.findings(
                report, sbom, image, row["consumers"]
            )
            if counts != row["counts"] or coverage != row["coverage"]:
                raise ValueError("Original raw findings or coverage differ")
        measurement_dispositions.append(
            {
                "consumers": row["consumers"],
                "status": row["status"],
                **reviewed.review(row, report, counts, go_receipt),
            }
        )
        for label in row["consumers"]:
            if label == protocol_helpers.DERIVED:
                if maintained is not None:
                    raise ValueError("Duplicate maintained protocol helper")
                maintained = image
                continue
            if label.startswith("protocol-test-sidecar:"):
                ref = label.split(":", 1)[1]
                if (
                    ref in helpers
                    or image["ref"] != ref
                    or image["descriptorRoot"] != ref.rsplit("@", 1)[-1]
                ):
                    raise ValueError("Protocol helper identity mismatch")
                helpers[ref] = image
                continue
            if label in observed:
                raise ValueError("Duplicate stage scan subject")
            observed[label] = image["configDigest"]
    reviewed.finish()
    # Upstream Mailpit and S3Mock still require their own immutable proof;
    # the maintained Mailpit has a separate actual build and scan identity.
    compose = subprocess.check_output(
        ["git", "show", revision + ":" + protocol_helpers.COMPOSE]
    ).decode("utf8")
    recipe = subprocess.check_output(
        ["git", "show", revision + ":" + protocol_helpers.RECIPE]
    )
    mailpit, s3mock = protocol_helpers.subjects(compose, recipe.decode("utf8"))
    if observed != matrix or set(helpers) != {mailpit, s3mock} or maintained is None:
        raise ValueError(
            "Incomplete original stage, base, scanner or protocol-helper set"
        )
    protocol_helpers.validate(
        revision,
        graph["scope"],
        recipe,
        helpers[mailpit],
        maintained,
        load("protocol-mailpit-build.json"),
        load("protocol-mailpit-build-metadata.json"),
    )
    protocol_helpers.validate_execution(
        revision,
        graph["scope"],
        maintained,
        load("protocol-mailpit-runtime.json"),
        note("protocol-mailpit-runtime-test-evidence.json"),
    )
    for directory in sorted((root / "objects").iterdir()):
        for name in ("identity.json", "base-root.json", "base-selected.json"):
            if (directory / name).is_file():
                note((directory / name).relative_to(root).as_posix())
    return {
        "revision": revision,
        "tree": graph["tree"],
        "measurements": len(rows),
        "measurementDispositions": measurement_dispositions,
        "reviewedScopeSHA256": reviewed_scope_sha,
        "privateFiles": files,
    }


def verify_archive(path, receipt):
    expected = receipt["privateFiles"]
    got = set()
    with tarfile.open(path, "r|gz") as tf:
        for member in tf:
            if not member.isfile() or member.name not in expected or member.name in got:
                raise ValueError("Invalid original report archive")
            row = expected[member.name]
            with tf.extractfile(member) as f:
                raw = hashlib.file_digest(f, "sha256").hexdigest()
            if member.size != row["bytes"] or raw != row["sha256"]:
                raise ValueError("Retained report bytes differ")
            got.add(member.name)
    if got != set(expected):
        raise ValueError("Missing original reports")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("revision")
    parser.add_argument(
        "--reviewed-scope-sha256",
        help="Exact dossier SHA256 approved by the independent acceptance review",
    )
    a = parser.parse_args()
    root = a.directory.resolve()
    if not root.is_relative_to((Path.cwd() / ".local").resolve()):
        raise ValueError("Private project evidence directory required")
    receipt = collect(root, a.revision, a.reviewed_scope_sha256)
    archive = root / "stage-originals.tar.gz"
    with tarfile.open(archive, "x:gz", compresslevel=1) as tf:
        for name in sorted(receipt["privateFiles"]):
            tf.add(root / name, arcname=name, recursive=False)
    verify_archive(archive, receipt)
    receipt["archiveSha256"] = sha(archive)
    with (root / "stage-originals.receipt.json").open("x", encoding="utf8") as f:
        json.dump(receipt, f, indent=2)
    print(
        "Locally verified",
        receipt["measurements"],
        "exact measurement subjects; originals sealed and reopened",
    )
