"""Freeze exact Git build inputs. Execute local builds only inside the retained candidate window."""

import argparse, hashlib, json, pathlib, re, subprocess, tarfile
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


def prepare(scope, revision, directory, source):
    plan = {"group": {"candidate": {"targets": []}}, "target": {}}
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
        common = {
            "context": str(source),
            "dockerfile": relative,
            "platforms": ["linux/amd64"],
            "args": {"VCS_REF": revision},
        }
        for name, tag in tags.items():
            target = f"{service}-{name}"
            plan["target"][target] = {**common, "tags": [tag]}
            if name == "stage":
                plan["target"][target]["target"] = stage
            plan["group"]["candidate"]["targets"].append(target)
        evidence["services"][service] = {
            "recipe": relative,
            "fileSha256": sha(source / relative),
            "stage": stage,
            "stageBase": froms[0][0],
            "finalBase": froms[1][0],
            "tags": tags,
        }
    save(directory / "bake.json", plan)
    save(directory / "input-matrix.json", evidence)
    return evidence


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
    run(
        [
            "docker",
            "buildx",
            "bake",
            "--file",
            str(out / "bake.json"),
            "--load",
            "--metadata-file",
            str(out / "bake-metadata.json"),
            "--progress",
            "plain",
            "candidate",
        ]
    )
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
