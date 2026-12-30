"""Bind the actual private Go build-stage material, not just the linked list.

No host cache, secrets or user data: the caller streams the immutable candidate
stage created by the same Bake. All original reports remain local until review.
"""

from pathlib import Path, PurePosixPath
from tempfile import SpooledTemporaryFile
import base64
import hashlib
import json
import os
import re
import stat
import tarfile
import zipfile

RAW_FILES = frozenset(
    {
        "lock-before.txt",
        "downloads.json",
        "selected-before.txt",
        "required-modules.txt",
        "download-verify.txt",
        "toolchain.json",
        "selected.json",
        "compile-packages.json",
        "test-packages.json",
        "export-sha256.txt",
        "test-result.json",
        "compile-verify.txt",
        "extracted-roots.txt",
        "go.mod",
        "go.sum",
    }
)
DIGEST = re.compile(r"[a-f0-9]{64}")
H1 = re.compile(r"h1:[A-Za-z0-9+/]{43}=")
MODULE = re.compile(r"[A-Za-z0-9._~/-]+")
VERSION = re.compile(r"v[0-9][A-Za-z0-9._+-]*")
CACHE = "/go/pkg/mod"
BUILD_CACHE = "/root/.cache/go-build"
# Exact Go 1.27.5 public distribution source manifests. They are checked
# against both actual trees (original base and selected immutable build stage).
VENDOR_MANIFESTS = {
    "/usr/local/go/src/vendor": (
        986,
        "94e8a66588033bd30b6547250898f776102314a08b2f6adbc05dc9caa0d0e65e",
        4,
    ),
    "/usr/local/go/src/cmd/vendor": (
        5927,
        "24e177a9f6bd5a310e19d09fe1d5cee5f8fee24779f93e97d8db33bfbf72b228",
        12,
    ),
}
VENDOR_COORDINATE_COUNT = 14
TOOL_ROOTS = {
    "/usr/local/go/bin": {"go", "gofmt"},
    "/usr/local/go/pkg/tool/linux_amd64": {"asm", "compile", "link"},
}
DERIVED_FILES = frozenset(
    {"physical-cache.json", "physical-exports.json", "compiler-vendor.json"}
)
MAIN = "shopmate-ai/edge"
MAX_RAW = 128 * 1024 * 1024
LICENSE = re.compile(
    r"^(?:licen[cs]e|copying|copyright|notice|patents|authors)(?:[._-].*)?$", re.I
)


class GoEvidenceError(ValueError):
    """A fixed, non-secret input/role proof failure (not an arbitrary tool log)."""


def need(predicate, message):
    if not predicate:
        raise GoEvidenceError(message)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def coord(module, version):
    need(
        isinstance(module, str)
        and isinstance(version, str)
        and MODULE.fullmatch(module)
        and VERSION.fullmatch(version)
        and all(x and x not in (".", "..") for x in module.split("/")),
        "Invalid exact Go module/version",
    )
    return module, version


def escaped(s):
    return "".join("!" + c.lower() if "A" <= c <= "Z" else c for c in s)


def unescape(s):
    result = re.sub(r"!([a-z])", lambda m: m[1].upper(), s)
    need(escaped(result) == s, "Invalid escaped Go cache coordinate")
    return result


def records(raw):
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder()
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        obj, pos = decoder.raw_decode(text, pos)
        need(isinstance(obj, dict), "Invalid Go JSON record")
        yield obj


def zip_material(reader, size, module, version):
    # The actual complete ZIP digest is independent of Go's tree H1 checksum.
    # Read only official license files from this archive; never extract paths.
    with SpooledTemporaryFile(max_size=8 * 1024 * 1024) as tmp:
        h = hashlib.sha256()
        seen = 0
        while chunk := reader.read(1024 * 1024):
            tmp.write(chunk)
            h.update(chunk)
            seen += len(chunk)
        need(seen == size, "Incomplete actual module ZIP")
        tmp.seek(0)
        prefix = module + "@" + version + "/"
        licenses = {}
        names = set()
        with zipfile.ZipFile(tmp) as z:
            for entry in z.infolist():
                name = entry.filename
                parts = PurePosixPath(name).parts
                canonical = name.rstrip("/")
                need(
                    name.startswith(prefix)
                    and not name.startswith("/")
                    and all(x and x not in (".", "..") for x in canonical.split("/"))
                    and ".." not in parts
                    and "\\" not in name
                    and name not in names,
                    "Invalid official module ZIP path",
                )
                names.add(name)
                mode = entry.external_attr >> 16
                need(not stat.S_ISLNK(mode), "Unexpected linked module ZIP member")
                if entry.is_dir():
                    continue
                relative = name[len(prefix) :]
                if (
                    "/" not in relative and LICENSE.fullmatch(relative)
                ) or relative.startswith("LICENSES/"):
                    need(
                        entry.file_size <= 4 * 1024 * 1024,
                        "Unexpected module license size",
                    )
                    licenses[relative] = sha(z.read(entry))
        need(names, "Empty actual module ZIP")
        return {"bytes": size, "sha256": h.hexdigest(), "licenseFiles": licenses}


def cache_rows(cid, stream):
    rows = {}
    administrative = {}

    def visit(pp, e, tf):
        need(pp.parts[0] == "download", "Unexpected actual module-cache root")
        if e.isdir():
            return
        need(e.isfile(), "Unexpected non-regular Go download-cache material")
        parts = pp.parts[1:]
        need(parts, "Invalid actual Go download-cache file")
        path = "/".join(parts)
        filename = parts[-1]
        extension = next(
            (x for x in (".ziphash", ".zip", ".mod", ".info") if filename.endswith(x)),
            None,
        )
        is_module = len(parts) > 2 and parts[-2] == "@v" and parts[0] != "sumdb"
        if not is_module or extension is None:
            sumdb_metadata = (
                len(parts) >= 3
                and parts[:2] == ("sumdb", "sum.golang.org")
                and (parts[2] in ("lookup", "tile") or parts[2:] == ("latest",))
            )
            lock_metadata = is_module and (
                filename in ("list", "list.lock")
                or (
                    filename.endswith(".lock")
                    and VERSION.fullmatch(unescape(filename[:-5]))
                )
            )
            need(
                sumdb_metadata or lock_metadata,
                "Unknown actual Go download-cache material",
            )
            need(path not in administrative, "Duplicate Go cache administrative file")
            with tf.extractfile(e) as f:
                administrative[path] = {
                    "bytes": e.size,
                    "sha256": hashlib.file_digest(f, "sha256").hexdigest(),
                }
            return
        key = coord(
            unescape("/".join(parts[:-2])), unescape(filename[: -len(extension)])
        )
        files = rows.setdefault(key, {})
        need(extension not in files, "Duplicate physical Go module input")
        with tf.extractfile(e) as f:
            if extension == ".zip":
                files[extension] = zip_material(f, e.size, *key)
            else:
                need(e.size <= 4 * 1024 * 1024, "Unexpected Go metadata size")
                raw = f.read()
                result = {"bytes": len(raw), "sha256": sha(raw)}
                if extension == ".ziphash":
                    value = raw.decode("ascii").strip()
                    need(H1.fullmatch(value), "Invalid physical Go ZIP H1")
                    result["h1"] = value
                if extension == ".mod":
                    # Go's Hash1 over the exact one-file go.mod payload.
                    line = (sha(raw) + "  go.mod\n").encode("ascii")
                    result["h1"] = "h1:" + base64.b64encode(
                        hashlib.sha256(line).digest()
                    ).decode("ascii")
                if extension == ".info":
                    version = json.loads(raw).get("Version")
                    need(version == key[1], "Actual Go .info version differs")
                    result["version"] = version
                files[extension] = result

    stream(cid, CACHE + "/cache/download", visit)
    need(rows, "Missing actual Go download-cache inventory")
    return {
        "modules": [
            {"module": k[0], "version": k[1], "files": v}
            for k, v in sorted(rows.items())
        ],
        "administrative": administrative,
    }


def exact_path(path):
    return (
        isinstance(path, str)
        and path.startswith("/")
        and "\\" not in path
        and all(x and x not in (".", "..") for x in path[1:].split("/"))
    )


def declared_exports(raw):
    result = {}
    for line in raw.decode().splitlines():
        h, path = line.split(maxsplit=1)
        need(
            DIGEST.fullmatch(h)
            and exact_path(path)
            and path.startswith(BUILD_CACHE + "/")
            and path not in result,
            "Invalid actual Go export-artifact identity",
        )
        result[path] = h
    need(result, "Missing actual compile export artifacts")
    return result


def regular_identity(entry, tf):
    need(entry.isfile() and entry.size >= 0, "Unexpected actual non-regular material")
    with tf.extractfile(entry) as f:
        h = hashlib.sha256()
        size = 0
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
            size += len(chunk)
    need(size == entry.size, "Incomplete actual material")
    return {"bytes": size, "sha256": h.hexdigest()}


def capture_exports(cid, stream, expected):
    observed = {}
    parents = set()
    root = PurePosixPath(BUILD_CACHE).name
    for path in expected:
        for parent in PurePosixPath(path).parents:
            if parent.as_posix() == BUILD_CACHE or parent.as_posix().startswith(
                BUILD_CACHE + "/"
            ):
                parents.add(parent.as_posix())
    seen_parents = set()

    def visit(pp, entry, tf):
        need(pp.parts[0] == root, "Wrong actual compiler export root")
        path = "/".join([BUILD_CACHE, *pp.parts[1:]])
        if path in parents:
            need(
                entry.isdir() and path not in seen_parents,
                "Invalid actual compiler export ancestor",
            )
            seen_parents.add(path)
        if path in expected:
            need(path not in observed, "Duplicate actual compiler export")
            observed[path] = regular_identity(entry, tf)

    # Do not retain or export unrelated mutable-cache bytes.
    stream(cid, BUILD_CACHE, visit)
    need(
        seen_parents == parents and set(observed) == set(expected),
        "Missing actual compiler export material",
    )
    return observed


def vendor_modules(raw, root):
    size, digest, count = VENDOR_MANIFESTS[root]
    need(
        len(raw) == size and sha(raw) == digest,
        "Go compiler public vendor manifest identity differs",
    )
    coords = set()
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("# "):
            words = line[2:].split()
            need(len(words) == 2, "Unreviewed compiler vendor replacement")
            key = coord(*words)
            need(key not in coords, "Duplicate compiler vendor module")
            coords.add(key)
    need(len(coords) == count, "Incomplete compiler vendor graph")
    return sorted(coords)


def vendor_tree(cid, stream):
    trees = {}
    for root in VENDOR_MANIFESTS:
        entries = {}
        manifests = []

        def visit(pp, entry, tf):
            need(pp.parts[0] == "vendor", "Wrong actual compiler vendor tree root")
            path = "/".join(pp.parts[1:])
            need(
                path not in entries and (not path or exact_path("/" + path)),
                "Invalid compiler vendor path",
            )
            meta = {"mode": entry.mode, "uid": entry.uid, "gid": entry.gid}
            if entry.isdir():
                meta["type"] = "directory"
            else:
                need(entry.isfile(), "Unreviewed linked/special compiler vendor source")
                meta["type"] = "file"
                if path == "modules.txt":
                    need(entry.size <= 65536, "Unexpected compiler vendor manifest")
                    with tf.extractfile(entry) as source:
                        raw = source.read()
                    need(len(raw) == entry.size, "Incomplete compiler vendor manifest")
                    manifests.append(raw.decode("utf8"))
                    meta.update({"bytes": len(raw), "sha256": sha(raw)})
                else:
                    meta.update(regular_identity(entry, tf))
            entries[path] = meta

        stream(cid, root, visit)
        need(len(manifests) == 1, "Missing actual compiler vendor manifest")
        trees[root] = {"manifest": manifests[0], "entries": entries}
    return trees


def toolchain_tree(cid, stream):
    trees = {}
    for root in TOOL_ROOTS:
        entries = {}

        def visit(pp, entry, tf):
            need(
                pp.parts[0] == PurePosixPath(root).name,
                "Wrong compiler executable tree",
            )
            path = "/".join(pp.parts[1:])
            need(
                path not in entries and (not path or exact_path("/" + path)),
                "Invalid compiler executable path",
            )
            meta = {"mode": entry.mode, "uid": entry.uid, "gid": entry.gid}
            if entry.isdir():
                meta["type"] = "directory"
            else:
                meta["type"] = "file"
                meta.update(regular_identity(entry, tf))
            entries[path] = meta

        stream(cid, root, visit)
        trees[root] = entries
    return trees


def verify_compiler_tree(entries):
    for path, item in entries.items():
        need(
            isinstance(item, dict)
            and (path == "" or exact_path("/" + path))
            and all(
                type(item.get(k)) is int and item[k] >= 0
                for k in ("mode", "uid", "gid")
            ),
            "Invalid actual compiler tree file identity",
        )
        if item.get("type") == "directory":
            need(
                set(item) == {"type", "mode", "uid", "gid"},
                "Invalid compiler tree directory",
            )
        else:
            need(
                item.get("type") == "file"
                and set(item) == {"type", "mode", "uid", "gid", "bytes", "sha256"}
                and type(item["bytes"]) is int
                and item["bytes"] >= 0
                and DIGEST.fullmatch(item["sha256"]),
                "Invalid compiler tree file",
            )
        if path:
            parent = "" if "/" not in path else path.rsplit("/", 1)[0]
            need(
                entries.get(parent, {}).get("type") == "directory",
                "Incomplete compiler tree hierarchy",
            )
    need(entries.get("", {}).get("type") == "directory", "Missing compiler tree root")


def image_identity(obj):
    identity = {
        k: obj[k]
        for k in (
            "id",
            "platformId",
            "configDigest",
            "descriptorRoot",
            "selectedManifest",
            "platform",
            "orderedDiffIDs",
        )
    }
    need(
        identity["platform"] == "linux/amd64"
        and all(
            re.fullmatch(r"sha256:[0-9a-f]{64}", identity[k])
            for k in ("id", "platformId", "configDigest", "descriptorRoot")
        )
        and (
            identity["selectedManifest"] is None
            or re.fullmatch(r"sha256:[0-9a-f]{64}", identity["selectedManifest"])
        )
        and identity["platformId"]
        in {identity["configDigest"], identity["selectedManifest"]}
        and identity["orderedDiffIDs"]
        and all(
            re.fullmatch(r"sha256:[0-9a-f]{64}", layer)
            for layer in identity["orderedDiffIDs"]
        ),
        "Invalid exact compiler base/stage image identity",
    )
    return identity


def verify_compiler_vendor(proof, base, stage):
    expected_base, expected_stage = image_identity(base), image_identity(stage)
    layers = expected_base["orderedDiffIDs"]
    need(
        set(proof)
        == {"base", "stage", "baseTrees", "stageTrees", "baseTools", "stageTools"}
        and proof["base"] == expected_base
        and proof["stage"] == expected_stage
        and expected_base["configDigest"] != expected_stage["configDigest"]
        and expected_stage["orderedDiffIDs"][: len(layers)] == layers
        and len(expected_stage["orderedDiffIDs"]) > len(layers),
        "Compiler vendor source is not bound to the selected build",
    )
    need(
        proof["baseTrees"] == proof["stageTrees"]
        and set(proof["stageTrees"]) == set(VENDOR_MANIFESTS),
        "Actual compiler vendor source differs from selected original base",
    )
    need(
        proof["baseTools"] == proof["stageTools"]
        and set(proof["stageTools"]) == set(TOOL_ROOTS),
        "Actual compiler executables differ from selected original base",
    )
    for root, entries in proof["stageTools"].items():
        verify_compiler_tree(entries)
        need(
            all(
                entries.get(name, {}).get("type") == "file"
                and entries[name]["bytes"] > 0
                and entries[name]["mode"] & 0o111
                for name in TOOL_ROOTS[root]
            ),
            "Missing actual executable compiler inputs",
        )
    coordinates = {}
    for root, tree in proof["stageTrees"].items():
        need(set(tree) == {"manifest", "entries"}, "Invalid compiler vendor tree")
        raw = tree["manifest"].encode("utf8")
        entries = tree["entries"]
        verify_compiler_tree(entries)
        manifest = entries.get("modules.txt", {})
        need(
            entries.get("", {}).get("type") == "directory"
            and manifest.get("type") == "file"
            and manifest.get("bytes") == len(raw)
            and manifest.get("sha256") == sha(raw)
            and len(entries) > 2,
            "Missing actual compiler vendor tree material",
        )
        for key in vendor_modules(raw, root):
            coordinates.setdefault(key, []).append(
                {"root": root, "manifestSha256": sha(raw)}
            )
    need(
        len(coordinates) == VENDOR_COORDINATE_COUNT,
        "Missing compiler vendor coordinates",
    )
    return [
        {"name": name, "version": version, "manifests": folders}
        for (name, version), folders in sorted(coordinates.items())
    ]


def capture(cid, stream, destination, base, stage, base_cid):
    destination.mkdir()
    seen = set()

    def visit(pp, e, tf):
        if e.isdir():
            need(pp.parts == ("go-inputs",), "Unexpected Go source-receipt directory")
            return
        need(
            e.isfile()
            and pp.parts[0] == "go-inputs"
            and len(pp.parts) == 2
            and pp.name in RAW_FILES
            and pp.name not in seen
            and e.size <= MAX_RAW,
            "Unexpected actual Go source/role receipt",
        )
        seen.add(pp.name)
        with tf.extractfile(e) as f, (destination / pp.name).open("xb") as out:
            while chunk := f.read(1024 * 1024):
                out.write(chunk)

    stream(cid, "/out/go-inputs", visit)
    need(seen == RAW_FILES, "Missing original Go source/role receipts")
    physical = cache_rows(cid, stream)
    exports = capture_exports(
        cid, stream, declared_exports((destination / "export-sha256.txt").read_bytes())
    )
    vendor = {
        "base": image_identity(base),
        "stage": image_identity(stage),
        "baseTrees": vendor_tree(base_cid, stream),
        "stageTrees": vendor_tree(cid, stream),
        "baseTools": toolchain_tree(base_cid, stream),
        "stageTools": toolchain_tree(cid, stream),
    }
    for name, value in (
        ("physical-cache.json", physical),
        ("physical-exports.json", exports),
        ("compiler-vendor.json", vendor),
    ):
        (destination / name).write_text(
            json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )


def physical_goenv_off(stage):
    """An empty official Go 1.27.5 EnvFile is admissible only with the exact stage ENV=off."""
    # golang/go f5502b774a978526436e7e00b1ddcdd37467d183:
    # cfg/cfg.go EnvFile (blob 78cbbb949e7c275a4ac4956722b9cd42d48a1383)
    # and envcmd/env.go MkEnv (blob 3d72c368b088a210461a85bb76f2e0dedb6cee8c).
    try:
        from stage_image_identity import regular, digest

        archive = Path(stage["archive"])
        if not archive.is_absolute() or archive.resolve(strict=True) != archive:
            return False
        for item in [*reversed(archive.parents), archive]:
            st = item.lstat()
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                return False
        before = archive.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            return False

        def identity(s):
            return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns

        with archive.open("rb") as stream:
            if identity(os.fstat(stream.fileno())) != identity(before):
                return False
            if (
                hashlib.file_digest(stream, "sha256").hexdigest()
                != stage["archiveSha256"]
            ):
                return False
            stream.seek(0)
            with tarfile.open(fileobj=stream, mode="r:") as saved:
                names = [m.name for m in saved.getmembers() if m.isfile()]
                if names.count("manifest.json") != 1:
                    return False
                rows = json.load(regular(saved, "manifest.json", 1024 * 1024))
                if len(rows) != 1:
                    return False
                config_path = rows[0]["Config"]
                if (
                    not re.fullmatch(r"sha256:[0-9a-f]{64}", stage["configDigest"])
                    or config_path != "blobs/sha256/" + stage["configDigest"][7:]
                    or names.count(config_path) != 1
                ):
                    return False
                raw = regular(saved, config_path, 16 * 1024 * 1024).read()
                if digest(raw) != stage["configDigest"]:
                    return False
                config = json.loads(raw)
            if not (
                identity(os.fstat(stream.fileno()))
                == identity(archive.lstat())
                == identity(before)
            ):
                return False
        env = config["config"]["Env"]
        return (
            config["os"] == "linux"
            and config["architecture"] == "amd64"
            and config["rootfs"]["type"] == "layers"
            and config["rootfs"]["diff_ids"] == stage["orderedDiffIDs"]
            and isinstance(env, list)
            and all(isinstance(value, str) for value in env)
            and [value for value in env if value.startswith("GOENV=")] == ["GOENV=off"]
        )
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError):
        return False


def validate(directory, linked, base, stage):
    raw = {name: (directory / name).read_bytes() for name in RAW_FILES}
    physical_raw = (directory / "physical-cache.json").read_bytes()
    physical = json.loads(physical_raw)
    need(
        set(physical) == {"modules", "administrative"}
        and isinstance(physical["administrative"], dict),
        "Invalid physical Go cache inventory schema",
    )
    for path, row in physical["administrative"].items():
        need(
            path
            and not PurePosixPath(path).is_absolute()
            and ".." not in PurePosixPath(path).parts
            and set(row) == {"bytes", "sha256"}
            and type(row["bytes"]) is int
            and row["bytes"] >= 0
            and DIGEST.fullmatch(row["sha256"]),
            "Invalid Go administrative cache identity",
        )
    cache = {}
    for row in physical["modules"]:
        key = coord(row["module"], row["version"])
        need(
            key not in cache
            and row["files"]
            and set(row["files"]) <= {".mod", ".info", ".zip", ".ziphash"},
            "Invalid actual cached Go coordinate",
        )
        for extension, meta in row["files"].items():
            need(
                type(meta["bytes"]) is int
                and meta["bytes"] > 0
                and DIGEST.fullmatch(meta["sha256"]),
                "Invalid actual Go input identity",
            )
            if extension == ".info":
                need(meta.get("version") == key[1], "Cached Go .info version differs")
            if extension == ".zip":
                licenses = meta.get("licenseFiles")
                need(
                    isinstance(licenses, dict)
                    and all(
                        (
                            "/" not in name
                            and LICENSE.fullmatch(name)
                            or name.startswith("LICENSES/")
                        )
                        and ".." not in PurePosixPath(name).parts
                        and DIGEST.fullmatch(h)
                        for name, h in licenses.items()
                    ),
                    "Invalid actual module archive license identities",
                )
        need(
            ".ziphash" not in row["files"] or ".zip" in row["files"],
            "Orphan physical Go ZIP checksum",
        )
        cache[key] = row["files"]
    hashes = {}
    for line in raw["lock-before.txt"].decode().splitlines():
        h, name = line.split(maxsplit=1)
        need(
            name in ("go.mod", "go.sum") and name not in hashes and DIGEST.fullmatch(h),
            "Invalid original Go lock checksum",
        )
        hashes[name] = h
    need(
        hashes == {name: sha(raw[name]) for name in ("go.mod", "go.sum")},
        "Go source lock changed during actual build",
    )
    need(
        all(
            raw[name].strip() == b"all modules verified"
            for name in ("download-verify.txt", "compile-verify.txt")
        ),
        "Original Go module verification did not finish",
    )
    env = json.loads(raw["toolchain.json"])
    need(
        env.get("GOOS") == env.get("GOHOSTOS") == "linux"
        and env.get("GOARCH") == env.get("GOHOSTARCH") == "amd64"
        and env.get("CGO_ENABLED") == "0"
        and env.get("GOTOOLCHAIN") == "local"
        and env.get("GOMODCACHE") == CACHE
        and env.get("GOVERSION") == "go1.27.5"
        and env.get("GOCACHE") == BUILD_CACHE
        and env.get("GOPROXY") == env.get("GOSUMDB") == "off"
        and (
            env.get("GOENV") == "off"
            or env.get("GOENV") == ""
            and physical_goenv_off(stage)
        )
        and all(not env.get(k) for k in ("GOPRIVATE", "GONOPROXY", "GONOSUMDB")),
        "Unexpected Go toolchain/ABI",
    )
    sums = {}
    for line in raw["go.sum"].decode().splitlines():
        module, version, value = line.split()
        suffix = version.endswith("/go.mod")
        version = version.removesuffix("/go.mod")
        key = (*coord(module, version), suffix)
        need(
            key not in sums and H1.fullmatch(value),
            "Invalid duplicate Go source lock identity",
        )
        sums[key] = value
    for key, files in cache.items():
        if ".mod" in files:
            need(
                H1.fullmatch(files[".mod"].get("h1", ""))
                and files[".mod"]["h1"] == sums.get((*key, True)),
                "Unverified physical Go module metadata checksum",
            )
    downloads = {}
    for row in records(raw["downloads.json"]):
        key = coord(row["Path"], row["Version"])
        module, version = key
        need(
            key not in downloads and not row.get("Error"),
            "Unknown or duplicate actual Go download",
        )
        prefix = (
            CACHE + "/cache/download/" + escaped(module) + "/@v/" + escaped(version)
        )
        root = CACHE + "/" + escaped(module) + "@" + escaped(version)
        need(
            all(
                row.get(k) == prefix + extension
                for k, extension in (
                    ("Info", ".info"),
                    ("GoMod", ".mod"),
                    ("Zip", ".zip"),
                )
            )
            and row.get("Dir") == root,
            "Actual Go source resolved outside exact private cache",
        )
        files = cache.get(key, {})
        need(
            set(files) == {".zip", ".ziphash", ".mod", ".info"}
            and row.get("Sum") == files[".ziphash"].get("h1") == sums.get((*key, False))
            and row.get("GoModSum") == files[".mod"].get("h1") == sums.get((*key, True))
            and H1.fullmatch(row.get("GoModSum", "")),
            "Actual Go source/feed checksum or archive missing",
        )
        downloads[key] = row
    selected = set()
    main = 0
    for row in records(raw["selected.json"]):
        need(
            not row.get("Error") and not row.get("Replace"),
            "Unreviewed Go module replacement/selection",
        )
        if row.get("Main"):
            need(
                row["Path"] == MAIN and row.get("Dir") == "/src",
                "Unexpected Go main module",
            )
            main += 1
            continue
        key = coord(row["Path"], row["Version"])
        need(
            key in cache and ".mod" in cache[key] and key not in selected,
            "Selected Go module lacks verified physical metadata",
        )
        selected.add(key)

    def coordinate_lines(name):
        result = set()
        for line in raw[name].decode("utf8").splitlines():
            module, sep, version = line.rpartition("@")
            need(sep and module and version, "Invalid positive Go graph coordinate")
            key = coord(module, version)
            need(key not in result, "Duplicate positive Go graph coordinate")
            result.add(key)
        need(result, "Missing positive Go graph coordinate")
        return result

    before = coordinate_lines("selected-before.txt")
    required = coordinate_lines("required-modules.txt")
    need(
        main == 1
        and selected
        and selected == before
        and required <= set(downloads) <= selected
        and len({key[0] for key in selected}) == len(selected),
        "Selected Go graph/downloaded source differs",
    )
    need(
        {k for k, v in cache.items() if ".zip" in v} == set(downloads),
        "Unreviewed physically downloaded Go source",
    )
    roots = set()
    for line in raw["extracted-roots.txt"].decode().splitlines():
        need(
            line.startswith(CACHE + "/") and ".." not in PurePosixPath(line).parts,
            "Unexpected extracted Go module path",
        )
        relative = line[len(CACHE) + 1 :]
        parts = relative.split("/")
        matches = [i for i, part in enumerate(parts) if "@v" in part]
        need(matches, "Missing extracted Go module coordinate")
        i = matches[0]
        module, version = "/".join(parts[: i + 1]).rsplit("@", 1)
        key = coord(unescape(module), unescape(version))
        roots.add(key)
    need(roots <= set(downloads), "Unreviewed extracted Go source material")
    exports = declared_exports(raw["export-sha256.txt"])
    export_raw = (directory / "physical-exports.json").read_bytes()
    observed = json.loads(export_raw)
    need(
        set(observed) == set(exports)
        and all(
            set(item) == {"bytes", "sha256"}
            and type(item["bytes"]) is int
            and item["bytes"] > 0
            and item["sha256"] == exports[path]
            for path, item in observed.items()
        ),
        "Actual final compiler export bytes differ",
    )
    compiler_raw = (directory / "compiler-vendor.json").read_bytes()
    compiler_vendor = verify_compiler_vendor(json.loads(compiler_raw), base, stage)

    def package_roles(name, require_export):
        mods = {}
        actual_exports = set()
        packages = set()
        for package in records(raw[name]):
            path = package.get("ImportPath")
            need(
                isinstance(path, str)
                and path
                and path not in packages
                and not package.get("Error")
                and not package.get("DepsErrors"),
                "Incomplete actual Go package graph",
            )
            packages.add(path)
            if package.get("Export"):
                need(
                    package["Export"] in exports if require_export else True,
                    "Missing actual Go compile export identity",
                )
                actual_exports.add(package["Export"])
            module = package.get("Module")
            if package.get("Standard"):
                need(
                    not module
                    and MODULE.fullmatch(path)
                    and exact_path("/" + path)
                    and package.get("Dir") == "/usr/local/go/src/" + path,
                    "Standard library actual source differs",
                )
                continue
            need(
                isinstance(module, dict) and not module.get("Replace"),
                "Unknown actual Go package owner",
            )
            # ForTest is restricted to this project's actual test graph.
            canonical = path
            if package.get("ForTest"):
                suffix = " [" + MAIN + ".test]"
                need(
                    not require_export
                    and package["ForTest"] == MAIN
                    and path.endswith(suffix),
                    "Unreviewed synthetic Go test package",
                )
                canonical = path[: -len(suffix)]
                if canonical == MAIN + "_test":
                    need(
                        module.get("Main")
                        and package.get("Name", "").endswith("_test"),
                        "Unreviewed synthetic external Go test package",
                    )
                    canonical = MAIN
            elif path == MAIN + ".test":
                need(
                    not require_export
                    and module.get("Main")
                    and package.get("Name") == "main",
                    "Unreviewed generated Go test binary",
                )
                canonical = MAIN
            need(
                MODULE.fullmatch(canonical)
                and all(x and x not in (".", "..") for x in canonical.split("/")),
                "Unexpected Go package import path",
            )
            owners = [
                name
                for name in [MAIN, *(key[0] for key in selected)]
                if canonical == name or canonical.startswith(name + "/")
            ]
            need(
                owners and module["Path"] == max(owners, key=len),
                "Go import path differs from exact longest module owner",
            )
            if module.get("Main"):
                need(
                    module["Path"] == MAIN
                    and module.get("Dir") == "/src"
                    and canonical == MAIN
                    and package.get("Dir") == "/src",
                    "Wrong actual Go package main module",
                )
                continue
            key = coord(module["Path"], module["Version"])
            need(
                key in roots
                and key in selected
                and (not require_export or package.get("Export")),
                "Actual Go package input or compiler export missing",
            )
            module_dir = downloads[key]["Dir"]
            expected_dir = module_dir + canonical[len(key[0]) :]
            need(
                module.get("Dir") == module_dir and package.get("Dir") == expected_dir,
                "Actual Go package physical source directory differs",
            )
            mods.setdefault(key, []).append(path)
        need(
            packages
            and (not require_export or exports and actual_exports == set(exports)),
            "Incomplete actual Go graph/export coverage",
        )
        return mods

    compile_roles = package_roles("compile-packages.json", True)
    test_roles = package_roles("test-packages.json", False)
    need(
        required == set(compile_roles) | set(test_roles),
        "Positive Go discovery differs from actual offline compile/test graph",
    )
    endings = []
    test_count = 0
    no_tests = False
    for row in records(raw["test-result.json"]):
        need(
            row.get("Action") not in ("fail", "build-fail"),
            "Original Go package test failed",
        )
        if row.get("Package") == MAIN:
            if row.get("Test") and row.get("Action") == "pass":
                test_count += 1
            elif not row.get("Test") and row.get("Action") in ("pass", "skip"):
                endings.append(row["Action"])
            if "[no test files]" in row.get("Output", ""):
                no_tests = True
    need(
        endings == ["pass"] or endings == ["skip"] and no_tests and test_count == 0,
        "Actual Go package test result is missing",
    )
    linked_set = {
        (row["name"], row["version"])
        for row in linked.values()
        if row["name"] != "stdlib"
    }
    need(
        linked.get("stdlib", {}).get("version") == "v" + env["GOVERSION"][2:]
        and linked_set
        and linked_set <= set(compile_roles),
        "Actual linked Go graph differs from compile inputs",
    )
    roles = []
    for key, files in sorted(cache.items()):
        roles.append(
            {
                "kind": "golang",
                "name": key[0],
                "version": key[1],
                "physicalFiles": files,
                "selected": key in selected,
                "extracted": key in roots,
                "compiledPackages": sorted(compile_roles.get(key, [])),
                "testGraphPackages": sorted(test_roles.get(key, [])),
                "linked": key in linked_set,
                "sourceArchive": ".zip" in files,
                "licenseFiles": files.get(".zip", {}).get("licenseFiles", {}),
                "manifestSha256": files.get(
                    ".zip", files.get(".mod", files.get(".info", {}))
                ).get("sha256"),
            }
        )
    need(
        all(
            r["manifestSha256"] and (not r["sourceArchive"] or r["licenseFiles"])
            for r in roles
        ),
        "Actual Go physical source/license identity requires review",
    )
    result = {
        "schema": 1,
        "rawSha256": {name: sha(data) for name, data in sorted(raw.items())}
        | {
            "physical-cache.json": sha(physical_raw),
            "physical-exports.json": sha(export_raw),
            "compiler-vendor.json": sha(compiler_raw),
        },
        "toolchain": env,
        "selectedCount": len(selected),
        "requiredSourceCount": len(required),
        "additionalActualDownloadedSourceCount": len(set(downloads) - required),
        "selectedMetadataOnlyCount": len(selected - set(downloads)),
        "physicalCoordinateCount": len(cache),
        "downloadedZipCount": len(downloads),
        "extractedCount": len(roots),
        "compiledModuleCount": len(compile_roles),
        "testGraphModuleCount": len(test_roles),
        "linkedModuleCount": len(linked_set),
        "compileExportCount": len(exports),
        "compilerVendor": compiler_vendor,
        "compilerVendorCoordinateCount": len(compiler_vendor),
        "testInvocation": {
            "terminal": endings[0],
            "passedTests": test_count,
            "noTestFiles": no_tests,
        },
        "roles": roles,
    }
    return result
