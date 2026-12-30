"""Bind the actual private Go build-stage material, not just the linked list.

No host cache, secrets or user data: the caller streams the immutable candidate
stage created by the same Bake. All original reports remain local until review.
"""

from pathlib import PurePosixPath
from tempfile import SpooledTemporaryFile
import base64
import hashlib
import json
import re
import stat
import zipfile

RAW_FILES = frozenset(
    {
        "lock-before.txt",
        "downloads.json",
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


def capture(cid, stream, destination):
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
    (destination / "physical-cache.json").write_text(
        json.dumps(physical, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def validate(directory, linked):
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
        and env.get("GOCACHE", "").startswith("/")
        and env.get("GOPROXY") == env.get("GOSUMDB") == env.get("GOENV") == "off"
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
            need(row["Path"] == MAIN, "Unexpected Go main module")
            main += 1
            continue
        key = coord(row["Path"], row["Version"])
        need(
            key in downloads and key not in selected,
            "Selected Go module lacks actual source",
        )
        selected.add(key)
    need(
        main == 1 and selected and selected == set(downloads),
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
    exports = {}
    for line in raw["export-sha256.txt"].decode().splitlines():
        h, path = line.split(maxsplit=1)
        need(
            DIGEST.fullmatch(h)
            and path.startswith(env["GOCACHE"] + "/")
            and ".." not in PurePosixPath(path).parts
            and path not in exports,
            "Invalid actual Go export-artifact identity",
        )
        exports[path] = h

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
                need(not module, "Standard library attributed to external Go module")
                continue
            need(
                isinstance(module, dict) and not module.get("Replace"),
                "Unknown actual Go package owner",
            )
            if module.get("Main"):
                need(module["Path"] == MAIN, "Wrong actual Go package main module")
                continue
            key = coord(module["Path"], module["Version"])
            need(
                key in roots
                and key in selected
                and (not require_export or package.get("Export")),
                "Actual Go package input or compiler export missing",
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
        | {"physical-cache.json": sha(physical_raw)},
        "toolchain": env,
        "selectedCount": len(selected),
        "physicalCoordinateCount": len(cache),
        "downloadedZipCount": len(downloads),
        "extractedCount": len(roots),
        "compiledModuleCount": len(compile_roles),
        "testGraphModuleCount": len(test_roles),
        "linkedModuleCount": len(linked_set),
        "compileExportCount": len(exports),
        "testInvocation": {
            "terminal": endings[0],
            "passedTests": test_count,
            "noTestFiles": no_tests,
        },
        "roles": roles,
    }
    return result
