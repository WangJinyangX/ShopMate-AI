"""Validate the actual source tar, not just a directory before packaging."""

import argparse
import hashlib
import re
import tarfile
from pathlib import Path, PurePosixPath


def verify(bundle):
    members, sums, links = set(), {}, {}
    ledger = None
    with tarfile.open(bundle, "r|gz") as archive:
        for info in archive:
            path = PurePosixPath(info.name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in info.name
                or not path.parts
                or path.parts[0] != "container-sources"
            ):
                raise ValueError("Invalid source package path")
            if str(path) in members:
                raise ValueError("Repeated source package path")
            members.add(str(path))
            if info.isdir():
                continue
            if len(path.parts) < 2:
                raise ValueError("Expected the source package directory")
            key = path.relative_to("container-sources").as_posix()
            if info.issym():
                link = PurePosixPath(info.linkname)
                if (
                    len(link.parts) != 1
                    or link.parts[0] in {".", ".."}
                    or "\\" in info.linkname
                ):
                    raise ValueError(
                        "Source symlink must target a sibling regular file"
                    )
                links[key] = (PurePosixPath(key).parent / link).as_posix()
                continue
            if not info.isfile():
                raise ValueError("Unexpected source package member type")
            stream = archive.extractfile(info)
            if key == "SHA256SUMS":
                if info.size > 16 * 1024 * 1024:
                    raise ValueError("Unexpected checksum ledger size")
                ledger = stream.read().decode("utf-8")
            else:
                sums[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    for name, target in links.items():
        if target not in sums:
            raise ValueError("Dangling or chained source symlink")
        sums[name] = sums[target]
    if not ledger or not sums:
        raise ValueError("Empty or missing source package checksum ledger")
    listed = {}
    for line in ledger.splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  (.+)", line)
        if not match or match[2] in listed:
            raise ValueError("Invalid or duplicate checksum ledger entry")
        listed[match[2]] = match[1]
    if sums != listed:
        raise ValueError(
            "Published source member set or bytes differ from the checksum ledger"
        )
    return len(sums)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    print(f"Verified {verify(parser.parse_args().bundle)} source-package members")
