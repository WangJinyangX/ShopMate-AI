"""Bind a runtime-only candidate to its original build, exact payload and checks."""

import argparse
import hashlib
import json
import re
import subprocess
import tarfile
from pathlib import Path

from container_layers import SHA, get_regular, write_runtime_archive

TAGS = {service: f"shopmate-ai-{service}:acceptance" for service in ("api", "web")}


def file_hash(path):
    with path.open("rb") as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def inspect(tag):
    return json.loads(subprocess.check_output(["docker", "image", "inspect", tag]))[0]


def stable(meta):
    return {
        "architecture": meta["Architecture"],
        "os": meta["Os"],
        "labelsAndRuntimeConfig": meta["Config"],
        "orderedDiffIDs": meta["RootFS"]["Layers"],
    }


def config_hash(value):
    return (
        "sha256:"
        + hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


def archive_configs(runtime):
    result = {}
    with tarfile.open(runtime, mode="r:") as archive:
        entries = json.load(get_regular(archive, "manifest.json", 1024 * 1024))
        for entry in entries:
            tags = entry["RepoTags"]
            if len(tags) != 1 or tags[0] not in TAGS.values() or tags[0] in result:
                raise ValueError("Unexpected tag in candidate")
            with get_regular(archive, entry["Config"], 16 * 1024 * 1024) as stream:
                result[tags[0]] = (
                    "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
                )
        if set(result) != set(TAGS.values()):
            raise ValueError("Incomplete candidate")
    return result


def prepare(original, runtime, receipt, revision):
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Expected complete source revision")
    original_meta = {service: inspect(tag) for service, tag in TAGS.items()}
    write_runtime_archive(original, runtime, list(TAGS.values()))
    configs = archive_configs(runtime)
    subprocess.run(["docker", "load", "-i", str(runtime)], check=True)
    data = {
        "schema": 1,
        "revision": revision,
        "originalArchiveSha256": file_hash(original),
        "candidateArchiveSha256": file_hash(runtime),
        "images": {},
    }
    with tarfile.open(original, "r:") as source:
        if "index.json" in source.getnames():
            descriptors = json.load(get_regular(source, "index.json", 1024 * 1024))[
                "manifests"
            ]
            if not all(
                SHA.fullmatch(d["digest"])
                and isinstance(d["mediaType"], str)
                and len(d["mediaType"]) < 128
                for d in descriptors
            ):
                raise ValueError("Unexpected original OCI metadata")
            # Preserve the original descriptor identities without publishing raw provenance fields.
            data["originalDescriptors"] = [
                {"digest": d["digest"], "mediaType": d["mediaType"]}
                for d in descriptors
            ]
    for service, tag in TAGS.items():
        before = original_meta[service]
        after = inspect(tag)
        state = stable(after)
        if (
            stable(before) != state
            or state["os"] != "linux"
            or state["architecture"] != "amd64"
            or state["labelsAndRuntimeConfig"]["Labels"].get(
                "org.opencontainers.image.revision"
            )
            != revision
        ):
            raise ValueError(
                "Reloaded candidate is not the tested Linux/amd64 runtime from the expected commit"
            )
        data["images"][service] = {
            "originalId": before["Id"],
            "loadedCandidateId": after["Id"],
            "configDigest": configs[tag],
            "runtimeConfigFingerprint": config_hash(state),
            "orderedDiffIDs": state["orderedDiffIDs"],
        }
    receipt.write_text(json.dumps(data, indent=2) + "\n")


def verify(runtime, receipt, revision, original=None, require_local_id=False):
    data = json.loads(receipt.read_bytes())
    if (
        data["schema"] != 1
        or data["revision"] != revision
        or set(data["images"]) != set(TAGS)
        or data["candidateArchiveSha256"] != file_hash(runtime)
        or (original and data["originalArchiveSha256"] != file_hash(original))
    ):
        raise ValueError(
            "Candidate evidence does not match the exact archive or commit"
        )
    configs = archive_configs(runtime)
    for name, tag in TAGS.items():
        live = inspect(tag)
        state = stable(live)
        recorded = data["images"][name]
        if (
            configs[tag] != recorded["configDigest"]
            or config_hash(state) != recorded["runtimeConfigFingerprint"]
            or state["orderedDiffIDs"] != recorded["orderedDiffIDs"]
            or state["labelsAndRuntimeConfig"]["Labels"].get(
                "org.opencontainers.image.revision"
            )
            != revision
            or (require_local_id and live["Id"] != recorded["loadedCandidateId"])
        ):
            raise ValueError("Live image identity differs from the candidate")
    return data


STACKS = {
    "shopmate-auth-ci",
    "shopmate-operations-ci",
    "shopmate-maintenance-ci",
    "shopmate-quality-ci",
    "shopmate-quality-holdout-ci",
}


def check_stack(project, receipt, revision):
    if project not in STACKS:
        raise ValueError("Unknown acceptance stack")
    data = json.loads(receipt.read_bytes())
    if (
        data.get("schema") != 1
        or data.get("revision") != revision
        or set(data["images"]) != set(TAGS)
    ):
        raise ValueError("Stack and candidate revisions differ")
    services = {"api": "api", "web": "web"}
    if project.startswith("shopmate-quality"):
        services["provider"] = "api"
    for service, candidate in services.items():
        ids = subprocess.check_output(
            [
                "docker",
                "ps",
                "--no-trunc",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--filter",
                f"label=com.docker.compose.service={service}",
                "--format",
                "{{.ID}}",
            ],
            text=True,
        ).splitlines()
        if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{64}", ids[0]):
            raise ValueError(f"{project}/{service}: expected one running container")
        state = (
            subprocess.check_output(
                [
                    "docker",
                    "container",
                    "inspect",
                    "--format",
                    "{{.Image}} {{.State.Running}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                    ids[0],
                ],
                text=True,
            )
            .strip()
            .split()
        )
        expected = data["images"][candidate]
        if (
            len(state) != 3
            or state[1:] != ["true", "healthy"]
            or state[0] not in {expected["loadedCandidateId"], expected["configDigest"]}
        ):
            raise ValueError(
                f"{project}/{service}: running image or health differs from candidate"
            )
        print(f"{project}/{service}: healthy verified candidate {state[0]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "verify", "stack"])
    parser.add_argument("--original", type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--project", choices=sorted(STACKS))
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    if args.action == "stack":
        if not args.project:
            parser.error("stack requires --project")
        check_stack(args.project, args.receipt, args.revision)
    elif not args.runtime:
        parser.error("prepare/verify require --runtime")
    elif args.action == "prepare":
        if args.original is None:
            parser.error("prepare requires --original")
        prepare(args.original, args.runtime, args.receipt, args.revision)
    else:
        verify(args.runtime, args.receipt, args.revision, args.original)
