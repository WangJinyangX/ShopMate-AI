"""Supplement missing notices for four exact historical Node tool packages."""

import hashlib
import json
import tarfile
from pathlib import PurePosixPath

RAW = "https://raw.githubusercontent.com/"
SPDX = RAW + "spdx/license-list-data/d46e94e2c78ceede1cfc63cfa0396472d2798d4c/text/"
# Actual pinned Node source, official npm registry and archived package metadata
# identify these exact versions. The optional canonical texts are not represented
# as copyright notices supplied by the package authors.
KNOWN = {
    "@npmcli/agent": (
        "4.0.2",
        "3612c09c2741e44541faddecee97c4618794909ecf0e3555e56ebabf38a379a8",
        (
            (
                "canonical-ISC.txt",
                SPDX + "ISC.txt",
                "f2ec607f67bb0dd3053b49835b02110d5cd0f8eb6da3aac4dc0b142a6b299be9",
            ),
            (
                "upstream-package.json",
                RAW + "npm/agent/db7852869c74ceb8985d7c36b291a2e7a866741c/package.json",
                "3612c09c2741e44541faddecee97c4618794909ecf0e3555e56ebabf38a379a8",
            ),
        ),
        "Upstream declares ISC and author GitHub Inc.; no applicable separate copyright notice or license file was found in that exact source tree. The canonical ISC text is not an original copyright notice.",
    ),
    "@sigstore/verify": (
        "3.1.1",
        "372eec1b379dd77b1872b4262f387ad6ba8e8efabf12f00be2e36e77e191a54c",
        (
            (
                "upstream-LICENSE",
                RAW
                + "sigstore/sigstore-js/c1dc7d4778a450787fc72b083f2490ad02b714c6/LICENSE",
                "364a130d2ca340bd56eb1e6d045fc6929bb0f9d0aa018f2c1949b29517e1cdd0",
            ),
        ),
        "Original licence from the exact upstream monorepo commit.",
    ),
    "spdx-exceptions": (
        "2.5.0",
        "0af9bd4b68c9e3d1bc7a9208881cbde84da140d564a3bb42cf53184c6e83f2e3",
        (
            (
                "upstream-README.md",
                RAW
                + "jslicense/spdx-exceptions.json/3aa64bec339abc6a3eca00c3436aaa7e154b8799/README.md",
                "554b19eee11d2964e9f7b244e47944c08d52ca75539260a04f3227e6c0144513",
            ),
            (
                "canonical-CC-BY-3.0.txt",
                SPDX + "CC-BY-3.0.txt",
                "e6bc9e9c474700b708f568bac9e5a8a9bcb2b1dad53442f5ba449fcb848b8e76",
            ),
        ),
        "Original README contains the Linux Foundation copyright and licensing attribution.",
    ),
    "spdx-license-ids": (
        "3.0.23",
        "669d0ba75505d331031cf79b0d208393601307f41cd4ae4355ce99e6eaef4c8c",
        (
            (
                "upstream-README.md",
                RAW
                + "jslicense/spdx-license-ids/a2a975daf48bbc2afdc8e7c304405b44c656fd53/README.md",
                "b4807793db6058c819f76c023362b7d522b3d19c9b41563fcc01c2b2c5b1ccd3",
            ),
            (
                "canonical-CC0-1.0.txt",
                SPDX + "CC0-1.0.txt",
                "a2010f343487d3f7618affe54f789f5487602331c0a8d03f49e9a7c547cf0499",
            ),
        ),
        "Original README declares CC0; the canonical text supplements that declaration.",
    ),
}


def supplement(archive, output, download):
    found = {}
    with tarfile.open(archive, "r:gz") as records:
        for item in records:
            if not item.isfile() or PurePosixPath(item.name).name != "package.json":
                continue
            data = records.extractfile(item).read()
            package = json.loads(data)
            name = package.get("name") if isinstance(package, dict) else None
            if name not in KNOWN:
                continue
            version, expected, _, _ = KNOWN[name]
            if (
                package.get("version") != version
                or hashlib.sha256(data).hexdigest() != expected
            ):
                raise ValueError(
                    "Historical tool package changed; review its original notices"
                )
            found[name] = expected
    evidence = []
    for name, expected in sorted(found.items()):
        version, _, files, explanation = KNOWN[name]
        folder = (
            output / "historical-tool-supplements" / name.lstrip("@").replace("/", "-")
        )
        folder.mkdir(parents=True, exist_ok=False)
        saved = []
        for filename, url, checksum in files:
            target = folder / filename
            download(url, target)
            if hashlib.sha256(target.read_bytes()).hexdigest() != checksum:
                raise ValueError(
                    "Historical tool notice differs from its reviewed upstream bytes"
                )
            saved.append(
                {
                    "file": target.relative_to(output).as_posix(),
                    "url": url,
                    "sha256": checksum,
                }
            )
        evidence.append(
            {
                "name": name,
                "version": version,
                "packageMetadataSha256": expected,
                "notes": explanation,
                "files": saved,
            }
        )
    return evidence
