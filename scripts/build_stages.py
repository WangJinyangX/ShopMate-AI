"""Freeze exact Git build inputs. Execute local builds only inside the retained candidate window."""

import argparse, hashlib, json, os, pathlib, re, subprocess, tarfile
from stage_execution import require_local_slot, validate_hosted_build
from stage_image_identity import bind, digest

ROOT = pathlib.Path.cwd()
STAGES = {
    "api": ("backend/Dockerfile", "dependencies"),
    "web": ("frontend/Dockerfile", "build"),
    "edge": ("deploy/edge/Dockerfile", "build"),
}


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def get(*args):
    return subprocess.check_output(args).decode("utf-8").strip()


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(p, data):
    with p.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def expected_bake_plan(evidence):
    # Bake resolves local contexts from its invocation directory by default.
    # The only authorized context is the separately verified Git archive.
    plan = {"group": {"candidate": {"targets": []}}, "target": {}}
    services = evidence["services"]
    scope = evidence["scope"]
    if (
        set(services) != set(STAGES)
        or not re.fullmatch("[a-f0-9]{40}", evidence["revision"])
        or not (
            scope == "acceptance"
            or re.fullmatch(r"(?:candidate-|dot7-a2-)[a-z0-9-]{2,28}", scope)
        )
    ):
        raise ValueError("Unexpected frozen build matrix")
    for service, (relative, stage) in STAGES.items():
        spec = services[service]
        tags = {
            "final": f"shopmate-ai-{service}:{evidence['scope']}",
            "stage": f"shopmate-ai-{service}:{evidence['scope']}-{stage}",
        }
        if spec["recipe"] != relative or spec["stage"] != stage or spec["tags"] != tags:
            raise ValueError("Unexpected frozen build recipe or tag")
        common = {
            "context": ".",
            "dockerfile": relative,
            "platforms": ["linux/amd64"],
            "args": {"VCS_REF": evidence["revision"]},
        }
        for name, tag in tags.items():
            target = f"{service}-{name}"
            plan["target"][target] = {**common, "tags": [tag]}
            if name == "stage":
                plan["target"][target]["target"] = stage
            plan["group"]["candidate"]["targets"].append(target)
    return plan


def prepare(scope, revision, directory, source):
    evidence = {
        "revision": revision,
        "tree": get("git", "rev-parse", revision + "^{tree}"),
        "scope": scope,
        "services": {},
    }
    for service, (relative, stage) in STAGES.items():
        content = (source / relative).read_text(encoding="utf-8")
        froms = re.findall(
            r"^FROM\s+(\S+)(?:\s+AS\s+([\w-]+))?\s*$", content, re.M | re.I
        )
        if (
            len(froms) != 2
            or froms[0][1] != stage
            or froms[1][1]
            or not all(re.search(r"@sha256:[a-f0-9]{64}$", f[0]) for f in froms)
        ):
            raise ValueError("Unexpected Dockerfile graph: " + relative)
        tags = {
            "final": f"shopmate-ai-{service}:{scope}",
            "stage": f"shopmate-ai-{service}:{scope}-{stage}",
        }
        evidence["services"][service] = {
            "recipe": relative,
            "fileSha256": sha(source / relative),
            "stage": stage,
            "stageBase": froms[0][0],
            "finalBase": froms[1][0],
            "tags": tags,
        }
    save(directory / "bake.json", expected_bake_plan(evidence))
    save(directory / "input-matrix.json", evidence)
    return evidence


def checked_archive_member(item, seen):
    path = pathlib.PurePosixPath(item.name)
    name = path.as_posix()
    if (
        path.is_absolute()
        or not path.parts
        or "\\" in item.name
        or any(part in ("", ".", "..") for part in item.name.rstrip("/").split("/"))
        or name in seen
        or not (item.isfile() or item.isdir())
    ):
        raise ValueError("Unexpected frozen source member")
    seen.add(name)
    return path


def archive_context_counts(archive):
    files, directories, seen = set(), set(), set()
    with tarfile.open(archive, "r:") as tar:
        for item in tar:
            path = checked_archive_member(item, seen)
            directories.update(
                parent.as_posix() for parent in path.parents if parent.parts
            )
            (directories if item.isdir() else files).add(path.as_posix())
    if not files or files & directories:
        raise ValueError("Invalid frozen source archive inventory")
    return {"files": len(files), "directories": len(directories)}


def valid_source_counts(counts):
    return (
        isinstance(counts, dict)
        and set(counts) == {"files", "directories"}
        and type(counts["files"]) is int
        and counts["files"] > 0
        and type(counts["directories"]) is int
        and counts["directories"] >= 0
    )


def verify_source_archive_counts(out, execution):
    archive = out / "source.tar"
    if (
        not archive.is_file()
        or archive.is_symlink()
        or archive.resolve() != archive
        or sha(archive) != execution.get("sourceArchiveSha256")
        or not valid_source_counts(execution.get("sourceContextCounts"))
        or archive_context_counts(archive) != execution.get("sourceContextCounts")
    ):
        raise ValueError("Original frozen source archive inventory differs")


def verify_frozen_context(out, source, evidence):
    if (
        out.resolve() != out
        or source != out / "source"
        or source.resolve() != source
        or not source.is_dir()
        or source.is_symlink()
    ):
        raise ValueError("Unexpected frozen source directory")
    archive = out / "source.tar"
    if (
        not archive.is_file()
        or archive.is_symlink()
        or sha(archive) != evidence.get("sourceArchiveSha256")
    ):
        raise ValueError("Frozen source archive identity differs")
    files, directories, seen = set(), set(), set()
    with tarfile.open(archive, "r:") as tar:
        for item in tar:
            path = checked_archive_member(item, seen)
            name = path.as_posix()
            for parent in path.parents:
                if parent.parts:
                    directories.add(parent.as_posix())
            actual = source.joinpath(*path.parts)
            if (
                not actual.resolve().is_relative_to(source)
                or actual.is_symlink()
                or actual.resolve() != actual
            ):
                raise ValueError("Frozen source path escaped its exact context")
            if item.isdir():
                if not actual.is_dir():
                    raise ValueError("Frozen source directory changed")
                directories.add(name)
            else:
                if (
                    not item.isfile()
                    or not actual.is_file()
                    or actual.stat().st_size != item.size
                ):
                    raise ValueError("Frozen source file changed")
                with tar.extractfile(item) as archived:
                    expected = hashlib.file_digest(archived, "sha256").hexdigest()
                if sha(actual) != expected:
                    raise ValueError("Frozen source file bytes changed")
                files.add(name)
    actual_files, actual_directories = set(), set()
    for path in source.rglob("*"):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Unexpected linked frozen source path")
        name = path.relative_to(source).as_posix()
        if path.is_dir():
            actual_directories.add(name)
        elif path.is_file():
            actual_files.add(name)
        else:
            raise ValueError("Unexpected frozen source path type")
    if (
        files != actual_files
        or directories != actual_directories
        or {"files": len(files), "directories": len(directories)}
        != evidence.get("sourceContextCounts")
    ):
        raise ValueError("Frozen source member set or original counts changed")
    if not all(
        sha(source / spec["recipe"]) == spec["fileSha256"]
        for spec in evidence["services"].values()
    ):
        raise ValueError("Frozen Dockerfile evidence changed")
    return {
        "files": len(files),
        "directories": len(directories),
        "sourceArchiveSha256": evidence["sourceArchiveSha256"],
        "contextMode": "frozen-source-cwd",
    }


def validate_context_proof(proof, execution, definition_sha):
    if (
        set(proof)
        != {
            "files",
            "directories",
            "sourceArchiveSha256",
            "contextMode",
            "bakeDefinitionSha256",
        }
        or proof["contextMode"] != "frozen-source-cwd"
        or type(proof["files"]) is not int
        or proof["files"] <= 0
        or type(proof["directories"]) is not int
        or proof["directories"] < 0
        or not valid_source_counts(execution.get("sourceContextCounts"))
        or {"files": proof["files"], "directories": proof["directories"]}
        != execution.get("sourceContextCounts")
        or not re.fullmatch("[a-f0-9]{64}", proof["sourceArchiveSha256"])
        or proof["sourceArchiveSha256"] != execution["sourceArchiveSha256"]
        or proof["bakeDefinitionSha256"] != definition_sha
    ):
        raise ValueError("Actual frozen Bake context evidence differs")


def run_scoped_bake(out, source, evidence):
    # Preserve the default filesystem entitlement checks. Fail rather than
    # accepting an ambient override which changes the context resolution or
    # disables those checks. No fs.read/allow flags are necessary here.
    if os.environ.get("BUILDX_BAKE_FILE_RELATIVE_PATHS", "") not in (
        "",
        "0",
        "false",
        "False",
        "FALSE",
    ):
        raise ValueError("Unexpected Bake relative path configuration")
    if os.environ.get("BUILDX_BAKE_ENTITLEMENTS_FS", "") not in (
        "",
        "1",
        "true",
        "True",
        "TRUE",
    ):
        raise ValueError("Bake filesystem checks must remain enabled")
    definition = out / "bake.json"
    metadata = out / "bake-metadata.json"
    if (
        not definition.is_file()
        or definition.is_symlink()
        or definition.resolve() != definition
        or json.loads(definition.read_bytes()) != expected_bake_plan(evidence)
        or metadata.exists()
        or metadata.is_symlink()
    ):
        raise ValueError("Unexpected scoped Bake definition or output")
    proof = verify_frozen_context(out, source, evidence)
    proof["bakeDefinitionSha256"] = sha(definition)
    validate_context_proof(proof, evidence, sha(definition))
    save(out / "source-context-proof.json", proof)
    run(
        [
            "docker",
            "buildx",
            "bake",
            "--file",
            str(definition),
            "--load",
            "--metadata-file",
            str(metadata),
            "--progress",
            "plain",
            "candidate",
        ],
        cwd=source,
    )


def inspect(ref):
    data = json.loads(get("docker", "image", "inspect", ref))[0]
    specific = json.loads(
        get("docker", "image", "inspect", "--platform", "linux/amd64", ref)
    )[0]
    ret = {
        "ref": ref,
        "id": data["Id"],
        "platformId": specific["Id"],
        "platform": specific["Os"] + "/" + specific["Architecture"],
        "orderedDiffIDs": specific["RootFS"]["Layers"],
        "repoDigests": data.get("RepoDigests") or [],
    }
    if (
        ret["platform"] != "linux/amd64"
        or not ret["orderedDiffIDs"]
        or data["RootFS"]["Layers"] != ret["orderedDiffIDs"]
    ):
        raise ValueError("Platform or layers incorrect")
    return ret


def base_config(ref, root, out):
    # Check the exact pinned official registry descriptor, not a mutable tag.
    def get_manifest(reference, d):
        raw = subprocess.check_output(
            ["docker", "buildx", "imagetools", "inspect", "--raw", reference]
        )
        if digest(raw) != d:
            if raw.endswith(b"\n") and digest(raw[:-1]) == d:
                raw = raw[:-1]
            else:
                raise ValueError("Exact registry descriptor identity mismatch")
        return raw, json.loads(raw)

    raw, doc = get_manifest(ref, root)
    (out / "base-root.json").write_bytes(raw)
    if "manifests" in doc:
        rows = [
            v
            for v in doc["manifests"]
            if v.get("platform", {}).get("os") == "linux"
            and v.get("platform", {}).get("architecture") == "amd64"
        ]
        if len(rows) != 1:
            raise ValueError("Ambiguous official platform")
        selected = rows[0]
        raw, doc = get_manifest(
            ref.split("@")[0] + "@" + selected["digest"], selected["digest"]
        )
        if len(raw) != selected["size"]:
            raise ValueError("Registry selected size mismatch")
        (out / "base-selected.json").write_bytes(raw)
    return doc["config"]["digest"]


def capture(obj, label, out, root, known_cfg=None):
    folder = out / "objects" / label
    folder.mkdir(parents=True, exist_ok=False)
    ar = folder / "image.tar"
    run(["docker", "image", "save", "-o", str(ar), obj["ref"]])
    if known_cfg is None and label.startswith("base-") and obj["id"] != root:
        known_cfg = base_config(obj["ref"], root, folder)
    proof = bind(ar, obj, root, known_cfg)
    result = {
        **obj,
        **proof,
        "archive": str(ar),
        "archiveSha256": sha(ar),
        "descriptorRoot": root,
    }
    save(folder / "identity.json", result)
    return result


def prefix(base, child):
    return (
        child["orderedDiffIDs"][: len(base["orderedDiffIDs"])] == base["orderedDiffIDs"]
    )


def runtime_binding(lineage, receipt):
    if lineage["revision"] != receipt["revision"] or set(receipt["images"]) != {
        "api",
        "web",
    }:
        raise ValueError("Wrong tested release candidate")
    summary = {}
    for role, result in receipt["images"].items():
        actual = lineage["services"][role]["final"]
        if (
            result["configDigest"] != actual["configDigest"]
            or result["orderedDiffIDs"] != actual["orderedDiffIDs"]
        ):
            raise ValueError(
                "Runtime candidate differs from the same graph final output"
            )
        summary[role] = {
            "configDigest": result["configDigest"],
            "orderedDiffIDs": result["orderedDiffIDs"],
            "descriptorRoot": actual["descriptorRoot"],
        }
    edge = lineage["services"]["edge"]["final"]
    summary["edge"] = {
        "configDigest": edge["configDigest"],
        "orderedDiffIDs": edge["orderedDiffIDs"],
        "descriptorRoot": edge["descriptorRoot"],
    }
    return {
        "sourceRevision": lineage["revision"],
        "candidateArchiveSha256": receipt["candidateArchiveSha256"],
        "images": summary,
        "promotionAllowed": False,
    }


def write_runtime_binding(directory, receipt):
    built = json.loads((directory / "built-lineage.json").read_bytes())
    result = runtime_binding(built, json.loads(receipt.read_bytes()))
    result["buildLineageSha256"] = sha(directory / "built-lineage.json")
    save(directory / "runtime-binding.json", result)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out", type=pathlib.Path, required=True)
    a.add_argument("--revision", required=True)
    a.add_argument("--scope", required=True)
    a.add_argument("--build", action="store_true")
    a.add_argument("--hosted", action="store_true")
    a.add_argument("--bind-runtime", type=pathlib.Path)
    x = a.parse_args()
    if not re.fullmatch(r"(?:candidate-|dot7-a2-)[a-z0-9-]{2,28}", x.scope) and not (
        x.hosted and x.scope == "acceptance"
    ):
        raise ValueError("Invalid scoped build tag")
    if (
        not re.fullmatch("[a-f0-9]{40}", x.revision)
        or get("git", "rev-parse", "HEAD") != x.revision
    ):
        raise ValueError("Wrong checked out revision")
    if get("git", "status", "--porcelain"):
        raise ValueError("Dirty checkout")
    out = x.out.resolve()
    if x.bind_runtime:
        if (
            x.build
            or x.hosted is False
            and not out.is_relative_to((ROOT / ".local").resolve())
        ):
            raise ValueError(
                "Runtime binding must describe the selected existing local or hosted graph"
            )
        if x.hosted:
            validate_hosted_build(x.revision)
        write_runtime_binding(out, x.bind_runtime)
        return

    out.mkdir(exist_ok=False, parents=True)
    if not x.build:
        prepare(x.scope, x.revision, out, ROOT)
        return
    # Root must have assigned the heavy window; only our current unique lock permits operations.
    if x.hosted:
        validate_hosted_build(x.revision)
    else:
        require_local_slot()
    source = out / "source"
    source.mkdir()
    archive = out / "source.tar"
    run(["git", "archive", "--format=tar", "-o", str(archive), x.revision])
    with tarfile.open(archive) as f:
        f.extractall(source, filter="data")
    evidence = prepare(x.scope, x.revision, out, source)
    evidence["sourceArchiveSha256"] = sha(archive)
    evidence["sourceContextCounts"] = archive_context_counts(archive)
    evidence["dockerVersion"] = get(
        "docker", "version", "--format", "{{.Server.Version}}"
    )
    evidence["buildxVersion"] = get("docker", "buildx", "version")
    save(out / "execution-identity.json", evidence)
    base_refs = sorted(
        {
            spec[name]
            for spec in evidence["services"].values()
            for name in ("stageBase", "finalBase")
        }
    )
    bases = {}
    for i, b in enumerate(base_refs):
        if (
            subprocess.run(
                ["docker", "image", "inspect", b],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            != 0
        ):
            run(["docker", "pull", "--platform", "linux/amd64", b])
        base = inspect(b)
        if not any(
            r.rsplit("@", 1)[-1] == b.rsplit("@", 1)[-1] for r in base["repoDigests"]
        ):
            raise ValueError("The requested immutable base digest is unconfirmed")
        bases[b] = capture(base, "base-" + str(i + 1), out, b.split("@")[1])
    save(out / "bases.json", bases)
    for item in evidence["services"].values():
        for tag in item["tags"].values():
            if (
                subprocess.run(
                    ["docker", "image", "inspect", tag],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                == 0
            ):
                raise ValueError("Existing scoped candidate tag")
    run_scoped_bake(out, source, evidence)
    meta = json.loads((out / "bake-metadata.json").read_bytes())
    for svc, spec in evidence["services"].items():
        for which, k in [("stage", "stageBase"), ("final", "finalBase")]:
            obj = inspect(spec["tags"][which])
            row = meta[svc + "-" + which]
            root = row.get("containerimage.digest")
            cfg = row.get("containerimage.config.digest")
            if (
                not root
                or (
                    row.get("containerimage.descriptor")
                    and row["containerimage.descriptor"]["digest"] != root
                )
                or not prefix(bases[spec[k]], obj)
            ):
                raise ValueError(
                    "Build metadata or ordered base layers differ: " + svc + " " + which
                )
            spec[which] = capture(obj, svc + "-" + which, out, root, cfg)
    save(out / "built-lineage.json", evidence)


if __name__ == "__main__":
    main()
