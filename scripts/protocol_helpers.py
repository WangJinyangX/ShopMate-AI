"""Bind the maintained internal Mailpit fixture without replacing its upstream evidence."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
from stage_image_identity import bind

RECIPE = "deploy/compose/mailpit.Dockerfile"
COMPOSE = "deploy/compose/compose.external-acceptance.yaml"
DERIVED = "protocol-test-maintained:mailpit"
SHA = re.compile(r"sha256:[a-f0-9]{64}")
PIN = r"[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}"
MAILPIT_IMAGE = (
    "${MAILPIT_ACCEPTANCE_IMAGE:-shopmate-ai-mailpit-acceptance:1.35.1-busybox-r13}"
)
CONFIG_FIELDS = (
    "User",
    "Entrypoint",
    "Cmd",
    "Healthcheck",
    "ExposedPorts",
    "WorkingDir",
    "Env",
    "Volumes",
    "StopSignal",
    "OnBuild",
)
LINKS = {"usr/local/bin/sendmail", "usr/sbin/sendmail"}
APK_DB = "lib/apk/db/installed"
FIXED = {
    "busybox": ("1.38.0-r9", "1.38.0-r13"),
    "busybox-binsh": ("1.38.0-r9", "1.38.0-r13"),
    "ssl_client": ("1.38.0-r9", "1.38.0-r13"),
    "musl": ("1.2.6-r7", "1.2.6-r9"),
}
UNCHANGED_FILES = {"mailpit", "etc/apk/repositories", "etc/alpine-release"}


def subjects(compose, recipe):
    """The upstream inputs and the maintained role are separate subjects."""
    image_lines = re.findall(r"(?m)^\s*image:\s*([^\s]+)\s*$", compose)
    upstream = re.findall(r"(?m)^FROM\s+(" + PIN + r")\s*$", recipe)
    immutable = [x for x in image_lines if re.fullmatch(PIN, x)]
    if (
        len(image_lines) != 2
        or image_lines.count(MAILPIT_IMAGE) != 1
        or len(immutable) != 1
        or len(upstream) != 1
        or not upstream[0].startswith("axllent/mailpit@")
        or not immutable[0].startswith("adobe/s3mock@")
        or "    build:\n      context: .\n      dockerfile: mailpit.Dockerfile\n"
        not in compose
        or len(re.findall(r"(?mi)^FROM\s", recipe)) != 1
    ):
        raise ValueError("Wrong maintained protocol-helper source")
    return upstream[0], immutable[0]


def same_file(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink)


def physical_role(image):
    """Read only public protocol entrypoints, actual APK metadata and config."""
    path = Path(image["archive"])
    if not path.is_file() or path.is_symlink() or path.resolve() != path.absolute():
        raise ValueError("Missing protocol-helper physical archive")
    st = path.lstat()
    if st.st_nlink != 1 or getattr(st, "st_file_attributes", 0) & 0x400:
        raise ValueError("Nonordinary protocol-helper archive")
    facts = {}
    packages = {}
    wanted = LINKS | UNCHANGED_FILES | {APK_DB}
    parents = {
        parent.as_posix()
        for x in wanted
        for parent in PurePosixPath(x).parents
        if parent.as_posix() != "."
    }
    with path.open("rb") as physical:
        opened = os.fstat(physical.fileno())
        if (
            same_file(st) != same_file(opened)
            or hashlib.file_digest(physical, "sha256").hexdigest()
            != image["archiveSha256"]
        ):
            raise ValueError("Changed protocol-helper archive")
        physical.seek(0)
        with tarfile.open(fileobj=physical, mode="r:") as ar:
            rows = json.load(ar.extractfile("manifest.json"))
            if len(rows) != 1:
                raise ValueError("Ambiguous protocol-helper archive")
            row = rows[0]
            config = ar.extractfile(row["Config"]).read()
            if "sha256:" + hashlib.sha256(config).hexdigest() != image["configDigest"]:
                raise ValueError("Wrong protocol-helper configuration")
            config = json.loads(config)
            if config["rootfs"]["diff_ids"] != image["orderedDiffIDs"]:
                raise ValueError("Wrong protocol-helper layers")
            for layer in row["Layers"]:
                seen = set()
                with ar.extractfile(layer) as packed, tarfile.open(
                    fileobj=packed, mode="r|*"
                ) as tf:
                    for member in tf:
                        name = member.name.removeprefix("./").rstrip("/")
                        if name in ("", ".") and member.isdir():
                            continue
                        if any(
                            x in name.split("/") for x in ("..", ".")
                        ) or name.startswith("/"):
                            raise ValueError("Noncanonical protocol-helper layer entry")
                        if name in parents and not member.isdir():
                            raise ValueError("Protocol-helper ancestor changed")
                        if name.rsplit("/", 1)[-1].startswith(".wh."):
                            directory, _, leaf = name.rpartition("/")
                            affected = (
                                directory + "/" if directory else ""
                            ) + leaf.removeprefix(".wh.")
                            if affected in parents | wanted or (
                                leaf == ".wh..wh..opq"
                                and (not directory or directory in parents)
                            ):
                                raise ValueError(
                                    "Protocol-helper role hidden by whiteout"
                                )
                        if name not in wanted:
                            continue
                        if name in seen:
                            raise ValueError(
                                "Duplicate protocol-helper role in one layer"
                            )
                        seen.add(name)
                        if name in UNCHANGED_FILES and member.isfile():
                            with tf.extractfile(member) as f:
                                facts[name] = {
                                    "bytes": member.size,
                                    "sha256": hashlib.file_digest(
                                        f, "sha256"
                                    ).hexdigest(),
                                    "mode": member.mode,
                                }
                        elif name in LINKS and member.issym():
                            facts[name] = member.linkname
                        elif (
                            name == APK_DB
                            and member.isfile()
                            and 0 < member.size < 4_000_000
                        ):
                            packages = {}
                            with tf.extractfile(member) as f:
                                for block in (
                                    f.read().decode("utf8").strip().split("\n\n")
                                ):
                                    names = [
                                        x[2:]
                                        for x in block.splitlines()
                                        if x.startswith("P:")
                                    ]
                                    versions = [
                                        x[2:]
                                        for x in block.splitlines()
                                        if x.startswith("V:")
                                    ]
                                    if (
                                        len(names) != 1
                                        or len(versions) != 1
                                        or names[0] in packages
                                    ):
                                        raise ValueError(
                                            "Invalid actual APK package identity"
                                        )
                                    packages[names[0]] = versions[0]
                        else:
                            raise ValueError("Unexpected protocol-helper role kind")
        if same_file(opened) != same_file(os.fstat(physical.fileno())) or same_file(
            st
        ) != same_file(path.lstat()):
            raise ValueError("Protocol-helper archive changed during physical read")
    if (
        set(facts) != LINKS | UNCHANGED_FILES
        or any(facts[x] != "/mailpit" for x in LINKS)
        or not packages
    ):
        raise ValueError(
            "Missing original Mailpit entrypoints or actual package identity"
        )
    return {
        "files": facts,
        "config": {k: config["config"].get(k) for k in CONFIG_FIELDS},
        "packages": packages,
    }


def role_pair(upstream, maintained):
    before, after = physical_role(upstream), physical_role(maintained)
    if any(before[k] != after[k] for k in ("files", "config")):
        raise ValueError(
            "Maintained Mailpit changed original entrypoints or configuration"
        )
    old, new = before["packages"], after["packages"]
    changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
    if changed != set(FIXED) or any(
        (old.get(k), new.get(k)) != expected for k, expected in FIXED.items()
    ):
        raise ValueError("Mailpit maintenance differs from its precise APK scope")
    return {"upstream": before, "maintained": after}


def verify_descriptors(image):
    # Independently rebind the saved physical root/config and every ordered layer,
    # rather than trusting two matching identity JSON files.
    local = dict(image)
    if (
        local["platformId"] == local["id"] == local["descriptorRoot"]
        and local["id"] != local["configDigest"]
    ):
        # Known containerd root display; bind independently proves the actual
        # selected manifest/config of precisely this saved root.
        local["platformId"] = local["configDigest"]
    path = Path(image["archive"])
    before = path.lstat()
    proof = bind(path, local, image["descriptorRoot"], image["configDigest"])
    if same_file(before) != same_file(path.lstat()) or any(
        image.get(k) != v for k, v in proof.items()
    ):
        raise ValueError("Protocol-helper physical descriptor proof differs")


def validate_execution(revision, scope, maintained, receipt, evidence_sha):
    tag = "shopmate-ai-mailpit-acceptance:" + scope
    project = "shopmate-external-" + scope
    command = [
        "docker",
        "compose",
        "-p",
        project,
        "-f",
        COMPOSE,
        "up",
        "-d",
        "--no-build",
        "--pull",
        "never",
    ]
    allowed = {
        maintained["id"],
        maintained["selectedManifest"],
        maintained["configDigest"],
        maintained["descriptorRoot"],
    }
    fields = {
        "revision",
        "scope",
        "project",
        "mailpitImage",
        "composeUp",
        "before",
        "after",
        "actualProtocolTestExit",
        "smtpVerified",
        "s3Verified",
        "protocolEvidenceSHA256",
        "remainingOwnContainers",
    }
    if (
        set(receipt) != fields
        or receipt["revision"] != revision
        or receipt["scope"] != scope
        or receipt["project"] != project
        or receipt["mailpitImage"] != tag
        or maintained["ref"] != tag
        or receipt["composeUp"] != command
        or receipt["actualProtocolTestExit"] != 0
        or receipt["smtpVerified"] is not True
        or receipt["s3Verified"] is not True
        or receipt["remainingOwnContainers"] != 0
        or receipt["protocolEvidenceSHA256"] != evidence_sha
        or not re.fullmatch("[a-f0-9]{64}", evidence_sha)
    ):
        raise ValueError("Missing actual protocol fixture verification or cleanup")
    before, after = receipt["before"], receipt["after"]
    if (
        set(before) != {"containerId", "imageID", "configDigest", "orderedDiffIDs"}
        or before != after
        or not re.fullmatch("[a-f0-9]{64}", before["containerId"])
        or before["imageID"] not in allowed
        or not SHA.fullmatch(before["imageID"])
        or before["configDigest"] != maintained["configDigest"]
        or before["orderedDiffIDs"] != maintained["orderedDiffIDs"]
    ):
        raise ValueError(
            "Actual protocol execution did not use the maintained physical helper"
        )
    return receipt


def validate(revision, scope, recipe, upstream, maintained, receipt, metadata):
    tag = "shopmate-ai-mailpit-acceptance:" + scope
    if (
        not re.fullmatch(r"(?:candidate-|dot7-a2-)[a-z0-9-]{2,28}", scope)
        or set(receipt)
        != {"revision", "recipeSha256", "tag", "base", "maintained", "physicalRole"}
        or receipt["revision"] != revision
        or receipt["recipeSha256"] != hashlib.sha256(recipe).hexdigest()
        or receipt["tag"] != tag
        or receipt["base"] != upstream
        or receipt["maintained"] != maintained
        or maintained["ref"] != tag
        or not SHA.fullmatch(maintained["descriptorRoot"])
        or metadata["containerimage.digest"] != maintained["descriptorRoot"]
        or metadata.get("containerimage.config.digest", maintained["configDigest"])
        != maintained["configDigest"]
        or not SHA.fullmatch(maintained["configDigest"])
        or maintained["platform"] != "linux/amd64"
        or maintained["configDigest"] == upstream["configDigest"]
        or len(maintained["orderedDiffIDs"]) <= len(upstream["orderedDiffIDs"])
        or maintained["orderedDiffIDs"][: len(upstream["orderedDiffIDs"])]
        != upstream["orderedDiffIDs"]
    ):
        raise ValueError("Maintained Mailpit helper does not match the actual build")
    if role_pair(upstream, maintained) != receipt["physicalRole"]:
        raise ValueError("Maintained Mailpit physical role receipt differs")
    verify_descriptors(upstream)
    verify_descriptors(maintained)
    return receipt


def build(root, lineage, upstream, read_image, capture):
    """One scoped ordinary build; all later scans bind its real OCI output."""
    source = root / "source" / RECIPE
    revision, scope = lineage["revision"], lineage["scope"]
    recipe = subprocess.check_output(["git", "show", revision + ":" + RECIPE])
    if (
        source.is_symlink()
        or not source.is_file()
        or source.resolve() != source.absolute()
        or source.read_bytes() != recipe
    ):
        raise ValueError("Mailpit recipe differs from reviewed source")
    tag = "shopmate-ai-mailpit-acceptance:" + scope
    metadata_path = root / "protocol-mailpit-build-metadata.json"
    receipt_path = root / "protocol-mailpit-build.json"
    if metadata_path.exists() or receipt_path.exists():
        raise ValueError(
            "Existing protocol-helper build requires scoped review, not overwrite"
        )
    present = subprocess.check_output(
        [
            "docker",
            "image",
            "ls",
            "--filter",
            "reference=" + tag,
            "--format",
            "{{.Repository}}:{{.Tag}}",
        ]
    )
    if present.strip():
        raise ValueError("Maintained helper tag already exists")
    subprocess.run(
        [
            "docker",
            "buildx",
            "build",
            "--platform",
            "linux/amd64",
            "--load",
            "--file",
            str(source),
            "--tag",
            tag,
            "--metadata-file",
            str(metadata_path),
            str(source.parent),
        ],
        check=True,
    )
    metadata = json.loads(metadata_path.read_bytes())
    if source.read_bytes() != recipe:
        raise ValueError("Mailpit recipe changed during build")
    maintained = capture(
        read_image(tag),
        "maintained-mailpit",
        root,
        metadata["containerimage.digest"],
        metadata.get("containerimage.config.digest"),
    )
    receipt = {
        "revision": revision,
        "recipeSha256": hashlib.sha256(recipe).hexdigest(),
        "tag": tag,
        "base": upstream,
        "maintained": maintained,
        "physicalRole": role_pair(upstream, maintained),
    }
    validate(revision, scope, recipe, upstream, maintained, receipt, metadata)
    with receipt_path.open("x", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2)
    return maintained
