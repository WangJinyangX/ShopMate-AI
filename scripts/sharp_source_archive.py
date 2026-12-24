"""Use one explicitly verified equivalent official archive, never disguised as the original."""

import hashlib
import json
import re
import tarfile
from pathlib import PurePosixPath

ORIGINAL = "https://github.com/harfbuzz/harfbuzz/archive/14.5.0.tar.gz"
RELEASE = "https://github.com/harfbuzz/harfbuzz/releases/download/14.5.0/harfbuzz-14.5.0.tar.xz"
RELEASE_SHA256 = "b7132e148358a45185c9feafd049dbaf243649d3c44414b3534d9c95d18592b9"
RELEASE_BYTES = 20262956
TAG_COMMIT = "863d3f7787c6df18d20e4535c5906bf3eb803bd5"
TAG_TREE = "84d47e0eedef99513b48e57e0072ca3668d54cbd"
TREE_URL = (
    f"https://api.github.com/repos/harfbuzz/harfbuzz/git/trees/{TAG_TREE}?recursive=1"
)
BLOB_COUNT = 3851
LICENSE_PATHS = {
    "COPYING",
    "perf/texts/COPYING",
    "src/ms-use/COPYING",
    "test/COPYING",
    "test/shape/data/aots/COPYING",
    "test/shape/data/text-rendering-tests/COPYING",
}


def verify_equivalence(archive, tree_file):
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if archive.stat().st_size != RELEASE_BYTES or digest != RELEASE_SHA256:
        raise ValueError("Official HarfBuzz release bytes do not match")
    tree = json.loads(tree_file.read_bytes())
    if tree.get("sha") != TAG_TREE or tree.get("truncated") is not False:
        raise ValueError("Incomplete or different immutable HarfBuzz tree")
    expected = {}
    for item in tree["tree"]:
        if item["type"] == "tree":
            continue
        path = PurePosixPath(item["path"])
        if (
            item["type"] != "blob"
            or item["mode"] not in {"100644", "100755", "120000"}
            or not re.fullmatch(r"[a-f0-9]{40}", item["sha"])
            or path.is_absolute()
            or ".." in path.parts
            or "\\" in item["path"]
            or str(path) != item["path"]
            or str(path) in expected
        ):
            raise ValueError("Unexpected official Git tree entry")
        expected[str(path)] = (item["sha"], item["mode"])
    if len(expected) != BLOB_COUNT or not LICENSE_PATHS <= expected.keys():
        raise ValueError("HarfBuzz source or original license scope differs")
    actual = {}
    with tarfile.open(archive, "r:xz") as source:
        for member in source:
            path = PurePosixPath(member.name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in member.name
                or not path.parts
                or path.parts[0] != "harfbuzz-14.5.0"
            ):
                raise ValueError("Unexpected HarfBuzz archive path")
            if member.isdir():
                continue
            relative = PurePosixPath(*path.parts[1:]).as_posix()
            if relative in actual:
                raise ValueError("Duplicate HarfBuzz source member")
            if member.isfile():
                algorithm = hashlib.sha1(f"blob {member.size}\0".encode())
                stream = source.extractfile(member)
                while chunk := stream.read(1024 * 1024):
                    algorithm.update(chunk)
                mode = "100755" if member.mode & 0o111 else "100644"
            elif member.issym():
                value = member.linkname.encode("utf-8")
                algorithm = hashlib.sha1(f"blob {len(value)}\0".encode() + value)
                mode = "120000"
            else:
                raise ValueError("Unexpected HarfBuzz source member type")
            actual[relative] = (algorithm.hexdigest(), mode)
    if actual != expected:
        raise ValueError(
            "Official HarfBuzz release differs from immutable Git blob/type/mode set"
        )
    return len(actual)


def download_sharp_source(url, target, download):
    if url != ORIGINAL:
        return download(url, target)
    # Explicit official release archive, not the GitHub tag archive bytes. The complete
    # file contents and executable/type modes are verified against the immutable tag tree.
    prefix = target.name.removesuffix("14.5.0.tar.gz")
    asset = target.with_name(prefix + "harfbuzz-14.5.0.tar.xz")
    tree = target.with_name(prefix + "harfbuzz-14.5.0-git-tree.json")
    receipt = download(RELEASE, asset)
    tree_receipt = download(TREE_URL, tree)
    count = verify_equivalence(asset, tree)
    return {
        **receipt,
        "requestedBuildSourceUrl": ORIGINAL,
        "equivalentOfficialSource": {
            "actualUrl": RELEASE,
            "releaseSha256": RELEASE_SHA256,
            "releaseBytes": RELEASE_BYTES,
            "tagCommit": TAG_COMMIT,
            "tagTree": TAG_TREE,
            "verifiedGitBlobs": count,
            "licensePaths": sorted(LICENSE_PATHS),
            "treeEvidence": tree_receipt,
            "originalArchiveByteIdentity": False,
        },
    }
