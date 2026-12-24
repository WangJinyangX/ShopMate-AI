"""Emit exact candidate identities, never unapproved release materials."""

import argparse
import hashlib
import json
import re
import tarfile
from pathlib import Path

from verify_source_bundle import verify


def digest(path):
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def require_digest(value):
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", value):
        raise ValueError("Invalid candidate digest")
    return value


def metadata(candidate, runtime, sources, revision):
    receipt = json.loads(candidate.read_bytes())
    if (
        not re.fullmatch(r"[a-f0-9]{40}", revision)
        or receipt["schema"] != 1
        or receipt["revision"] != revision
        or receipt["candidateArchiveSha256"] != digest(runtime)
        or set(receipt["images"]) != {"api", "web"}
    ):
        raise ValueError("Metadata does not identify the validated candidate")
    members = verify(sources)
    with tarfile.open(sources, "r:gz") as bundle:
        with bundle.extractfile("container-sources/candidate.json") as data:
            if data.read() != candidate.read_bytes():
                raise ValueError("Corresponding-source candidate receipt differs")
        with bundle.extractfile("container-sources/manifest.json") as data:
            manifest_hash = "sha256:" + hashlib.file_digest(data, "sha256").hexdigest()
    images = {}
    for service, image in receipt["images"].items():
        layers = [require_digest(layer) for layer in image["orderedDiffIDs"]]
        if not layers:
            raise ValueError("Missing candidate layers")
        images[service] = {
            **{
                key: require_digest(image[key])
                for key in (
                    "originalId",
                    "loadedCandidateId",
                    "configDigest",
                    "runtimeConfigFingerprint",
                )
            },
            "orderedDiffIDs": layers,
        }
    return {
        "schema": 1,
        "promotionAllowed": False,
        "revision": revision,
        "images": images,
        "originalArchiveSha256": require_digest(receipt["originalArchiveSha256"]),
        "candidateArchiveSha256": require_digest(receipt["candidateArchiveSha256"]),
        "candidateReceiptSha256": digest(candidate),
        "sourceArchiveSha256": digest(sources),
        "sourceManifestSha256": manifest_hash,
        "verifiedSourceMembers": members,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("candidate", "runtime", "sources", "output"):
        parser.add_argument("--" + field, required=True, type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    result = metadata(args.candidate, args.runtime, args.sources, args.revision)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
