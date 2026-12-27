"""Collect corresponding sources for the exact API/Web images before distribution."""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from container_layers import inspect_images
from container_candidate import verify
from historical_tool_licenses import KNOWN, RAW, supplement
from sharp_source_archive import TREE_URL, download_sharp_source

NOTICE_URLS = {url for _, _, files, _ in KNOWN.values() for _, url, _ in files}


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def open_source(request):
    """Retry a busy source mirror only before any response bytes are consumed."""
    for delay in (2, 8):
        try:
            return urllib.request.urlopen(request, timeout=120)
        except urllib.error.HTTPError as error:
            if error.code != 503:
                raise
            error.close()
            print(f"Source server busy (503): {request.host}, retrying in {delay}s")
            time.sleep(delay)
    return urllib.request.urlopen(request, timeout=120)


def download(url, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "ShopMate-source-bundle"}
    location = url
    pull_patch = re.fullmatch(
        r"https://patch-diff\.githubusercontent\.com/raw/([\w.-]+/[\w.-]+)/pull/(\d+)\.patch",
        url,
    )
    github_file = url in NOTICE_URLS or re.fullmatch(
        re.escape(RAW)
        + r"lovell/sharp-libvips/v\d+\.\d+\.\d+/(versions\.properties|build/posix\.sh|THIRD-PARTY-NOTICES\.md|LICENSE)",
        url,
    )
    if github_file:
        # Request the same pinned bytes directly through the Contents API.
        owner, repo, ref, path = url.removeprefix(RAW).split("/", 3)
        location = (
            f"https://api.github.com/repos/{owner}/{repo}/contents/{path}?ref={ref}"
        )
        headers["Accept"] = "application/vnd.github.raw+json"
    elif pull_patch:
        repo, number = pull_patch.groups()
        location = f"https://api.github.com/repos/{repo}/pulls/{number}"
        headers["Accept"] = "application/vnd.github.v3.patch"
    request = urllib.request.Request(location, headers=headers)
    # Shared runners can exhaust the anonymous API quota. Never forward this
    # read-only token to redirected downloads or other upstream hosts.
    if (github_file or pull_patch or url == TREE_URL) and (
        token := os.environ.get("SHOPMATE_PATCH_TOKEN")
    ):
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with open_source(request) as response:
        if (
            pull_patch
            and response.headers.get_content_type() != "application/vnd.github.v3.patch"
        ):
            raise ValueError(f"GitHub did not return a pull request patch: {url}")
        size = response.headers.get("Content-Length")
        with target.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        if size is not None and target.stat().st_size != int(size):
            raise ValueError("Incomplete source download")
    receipt = {"url": url, "file": target.name, "sha256": sha256(target)}
    if location != url:
        receipt["resolvedUrl"] = location
    return receipt


def verify_release_checksum(checksum_file, filename, digest):
    records = [
        line.split()
        for line in checksum_file.read_text().splitlines()
        if line.split() and line.split()[-1] == filename
    ]
    if records != [[digest, filename]] or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Node source does not match its official release checksum")


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def record_package(origins, package):
    # One APKBUILD can assign different licenses to its subpackages.
    packages = origins.setdefault((package["o"], package["c"]), {})
    key = (package["P"], package["V"])
    if packages.setdefault(key, package["L"]) != package["L"]:
        raise ValueError("Conflicting Alpine package license")


def package_index(packages):
    return [
        {"name": name, "version": version, "license": license_id}
        for (name, version), license_id in sorted(packages.items())
    ]


def apk_packages(text):
    return [
        fields
        for block in text.split("\n\n")
        if (fields := dict(re.findall(r"^([PVLoc]):(.*)$", block, re.M)))
    ]


def collect(
    api, web, output, image_archive, runtime_archive, candidate_receipt, revision
):
    candidate = verify(
        runtime_archive,
        candidate_receipt,
        revision,
        image_archive,
        require_local_id=True,
    )
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"images": {}, "downloads": [], "alpineSources": []}
    origins = {}
    expected_images = {}
    final_packages = {}
    for name, image in [("api", api), ("web", web)]:
        metadata = json.loads(run("docker", "image", "inspect", image))[0]
        original_id = candidate["images"][name]["originalId"]
        expected_images[original_id] = metadata["RootFS"]["Layers"]
        manifest["images"][name] = {
            "id": metadata["Id"],
            "originalId": original_id,
            "configDigest": candidate["images"][name]["configDigest"],
            "revision": metadata["Config"]["Labels"][
                "org.opencontainers.image.revision"
            ],
        }
        installed = run(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "cat",
            image,
            "/lib/apk/db/installed",
        )
        packages = apk_packages(installed)
        (output / f"{name}-apk.json").write_text(json.dumps(packages, indent=2) + "\n")
        final_packages[name] = packages
    chains, layers, layer_details = inspect_images(
        image_archive, expected_images, output / "historical-tool-notices.tar.gz"
    )
    manifest["historicalToolSupplements"] = supplement(
        output / "historical-tool-notices.tar.gz", output, download
    )
    manifest["layerInventories"] = {}
    nginx_versions = set()
    for name, metadata in manifest["images"].items():
        latest_database = None
        metadata["layers"] = chains[metadata["originalId"]]
        for digest in metadata["layers"]:
            layer = layer_details[digest]
            for database in layers[digest]:
                packages = apk_packages(database)
                if not packages:
                    raise ValueError(
                        "A distributed Alpine database contains no packages"
                    )
                latest_database = packages
                for package in packages:
                    if not all(package.get(key) for key in ("P", "V", "o", "L")):
                        raise ValueError("Incomplete Alpine package identity")
                    if package["o"] == "nginx" and "c" not in package:
                        nginx_versions.add(package["V"].split("-r", 1)[0])
                    else:
                        record_package(origins, package)
                (output / f"apk-{digest[7:]}.json").write_text(
                    json.dumps(packages, indent=2) + "\n"
                )
            manifest["layerInventories"][digest] = {
                "hasApkDatabase": bool(layers[digest]),
                "toolPackages": layer["toolPackages"],
                "toolNotices": layer["toolNotices"],
            }
        if latest_database != final_packages[name]:
            raise ValueError(
                "Latest archived Alpine database differs from the tested runtime"
            )
    for version in sorted(nginx_versions):
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("Unexpected nginx version")
        manifest["downloads"].append(
            download(
                f"https://nginx.org/download/nginx-{version}.tar.gz",
                output / f"nginx-{version}.tar.gz",
            )
        )

    # These binaries are copied from a separate, signed APK install, and may
    # not appear in the final image's installed-package database.
    receipt = run(
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "cat",
        api,
        "/app/licenses/poppler-utils.apk-info",
    )
    copied = apk_packages(receipt)
    if (
        len(copied) != 1
        or copied[0].get("P") != "poppler-utils"
        or copied[0].get("o") != "poppler"
        or not all(copied[0].get(k) for k in ("V", "L", "c"))
    ):
        raise ValueError("Missing signed APK origin for copied PDF utilities")
    binary_sums = run(
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "sh",
        api,
        "-ec",
        "sha256sum -c /app/licenses/poppler-utils.SHA256SUMS >/dev/null && cat /app/licenses/poppler-utils.SHA256SUMS",
    )
    paths = {
        line.split("  ", 1)[1]
        for line in binary_sums.splitlines()
        if re.fullmatch(r"[a-f0-9]{64}  /usr/bin/[a-z0-9]+", line)
    }
    if len(binary_sums.splitlines()) != 3 or paths != {
        "/usr/bin/pdfinfo",
        "/usr/bin/pdftotext",
        "/usr/bin/pdftoppm",
    }:
        raise ValueError("Unexpected copied PDF utility set")
    record_package(origins, copied[0])
    manifest["copiedPdfUtilities"] = {
        "package": copied[0],
        "sha256sums": binary_sums.splitlines(),
    }

    recipes = output / "alpine"
    recipes.mkdir()
    git_dir = output.parent / (output.name + "-aports.git")
    subprocess.run(["git", "init", "--bare", str(git_dir)], check=True)
    subprocess.run(
        ["git", "-C", str(git_dir), "config", "core.autocrlf", "false"], check=True
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(git_dir),
            "remote",
            "add",
            "origin",
            "https://github.com/alpinelinux/aports.git",
        ],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(git_dir), "config", "remote.origin.promisor", "true"],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(git_dir),
            "config",
            "remote.origin.partialclonefilter",
            "blob:none",
        ],
        check=True,
    )
    for (origin, commit), packages in sorted(origins.items()):
        print(f"Collecting Alpine source: {origin}@{commit}", flush=True)
        if not re.fullmatch(r"[a-zA-Z0-9+_.-]+", origin) or not re.fullmatch(
            r"[a-f0-9]{40}", commit
        ):
            raise ValueError("Invalid Alpine source identity")
        subprocess.run(
            [
                "git",
                "-C",
                str(git_dir),
                "fetch",
                "--depth=1",
                "--filter=blob:none",
                "origin",
                commit,
            ],
            check=True,
        )
        paths = run("git", "-C", str(git_dir), "ls-tree", "-r", "--name-only", commit)
        matches = [p for p in paths.splitlines() if p.endswith(f"/{origin}/APKBUILD")]
        if len(matches) != 1:
            raise ValueError(f"Cannot locate exact recipe for {origin}@{commit}")
        recipe = matches[0].removesuffix("/APKBUILD")
        target = recipes / f"{origin}-{commit}"
        target.mkdir()
        archive = subprocess.check_output(
            [
                "git",
                "-C",
                str(git_dir),
                "archive",
                f"{commit}:{recipe}",
            ]
        )
        with tarfile.open(fileobj=io.BytesIO(archive)) as source:
            source.extractall(target, filter="data")
        manifest["alpineSources"].append(
            {
                "origin": origin,
                "commit": commit,
                "recipe": recipe,
                "directory": target.name,
                "packages": package_index(packages),
            }
        )

    # Use Alpine's checksum-aware source fetcher, not a second APKBUILD parser.
    # Only this new output directory is writable in the disposable helper.
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--env",
            "DISTFILES_MIRROR=https://distfiles.alpinelinux.org/distfiles/v3.24",
            "--mount",
            f"type=bind,source={output.resolve()},target=/sources",
            "alpine:3.24",
            "sh",
            "-ec",
            "apk add --no-cache abuild git; "
            + "for recipe in /sources/alpine/*; do "
            + 'cd "$recipe"; mkdir distfiles; '
            + 'SRCDEST="$recipe/distfiles" abuild -F fetch verify; done',
        ],
        check=True,
    )

    library = json.loads(
        run(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "node",
            api,
            "-e",
            "const fs=require('fs');const p='node_modules/@img/sharp-libvips-linuxmusl-x64/';"
            "console.log(JSON.stringify({package:JSON.parse(fs.readFileSync(p+'package.json')),"
            "versions:JSON.parse(fs.readFileSync(p+'versions.json'))}))",
        )
    )
    version = library["package"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Unexpected sharp-libvips version")
    sharp = output / "sharp-libvips"
    sharp.mkdir()
    base = f"https://raw.githubusercontent.com/lovell/sharp-libvips/v{version}/"
    for filename in [
        "versions.properties",
        "build/posix.sh",
        "THIRD-PARTY-NOTICES.md",
        "LICENSE",
    ]:
        manifest["downloads"].append(download(base + filename, sharp / filename))
    installed_notice = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "cat",
            api,
            "/app/licenses/sharp-libvips-NOTICES.txt",
        ]
    )
    if installed_notice != (sharp / "THIRD-PARTY-NOTICES.md").read_bytes():
        raise ValueError(
            "Installed sharp-libvips notice differs from its source version"
        )
    manifest["downloads"].append(
        download(
            f"https://codeload.github.com/lovell/sharp-libvips/tar.gz/refs/tags/v{version}",
            sharp / f"sharp-libvips-v{version}.tar.gz",
        )
    )
    properties = dict(
        re.findall(
            r"^(VERSION_\w+)=(\S+)$", (sharp / "versions.properties").read_text(), re.M
        )
    )
    for key, value in library["versions"].items():
        prop = "VERSION_" + key.upper().replace("-", "_")
        if properties[prop] != value:
            raise ValueError(f"sharp-libvips source version mismatch: {key}")
    urls = []
    for line in (sharp / "build/posix.sh").read_text().splitlines():
        if not line.lstrip().startswith("$CURL ") or " | " not in line:
            continue
        url = line.strip().removeprefix("$CURL ").split(" | ", 1)[0]
        url = re.sub(
            r"\$\(without_patch \$(VERSION_\w+)\)",
            lambda m: properties[m[1]].rsplit(".", 1)[0],
            url,
        )
        url = re.sub(
            r"\$\(without_prerelease \$(VERSION_\w+)\)",
            lambda m: properties[m[1]].split("-", 1)[0],
            url,
        )
        url = re.sub(
            r"\$\{(VERSION_\w+)//\./([_-])\}",
            lambda m: properties[m[1]].replace(".", m[2]),
            url,
        )
        url = re.sub(r"\$\{(VERSION_\w+)\}", lambda m: properties[m[1]], url)
        if "$" in url or not url.startswith("https://"):
            raise ValueError(f"Unresolved sharp-libvips source URL: {url}")
        urls.append(url)
    if len(urls) < len(library["versions"]):
        raise ValueError("Incomplete sharp-libvips source list")
    for index, url in enumerate(urls):
        print(f"Collecting sharp-libvips source: {url}", flush=True)
        manifest["downloads"].append(
            download_sharp_source(
                url,
                sharp / "sources" / f"{index:02d}-{url.rsplit('/', 1)[-1]}",
                download,
            )
        )

    node_version = run(
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "node",
        api,
        "--version",
    )
    if not re.fullmatch(r"v\d+\.\d+\.\d+", node_version):
        raise ValueError("Unexpected Node source version")
    node_name = f"node-{node_version}.tar.xz"
    checksum_file = output / "node-SHASUMS256.txt"
    manifest["downloads"].append(
        download(
            f"https://nodejs.org/dist/{node_version}/SHASUMS256.txt", checksum_file
        )
    )
    receipt = download(
        f"https://nodejs.org/dist/{node_version}/{node_name}", output / node_name
    )
    verify_release_checksum(checksum_file, node_name, receipt["sha256"])
    manifest["downloads"].append(receipt)
    notices = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "sh",
            api,
            "-ec",
            "find node_modules -type f \\( -iname '*license*' -o -iname '*notice*' -o -name package.json \\) > /tmp/notices; "
            + "tar -czf - -T /tmp/notices /usr/local/LICENSE",
        ]
    )
    (output / "npm-notices.tar.gz").write_bytes(notices)
    web_notices = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "tar",
            web,
            "-czf",
            "-",
            "/usr/share/nginx/html/licenses",
            "/usr/share/nginx/html/images/credits.json",
        ]
    )
    (output / "browser-notices.tar.gz").write_bytes(web_notices)
    (output / "README.md").write_bytes(
        (
            Path(__file__).resolve().parents[1] / "docs/container-distribution.md"
        ).read_bytes()
    )
    (output / "candidate.json").write_bytes(candidate_receipt.read_bytes())
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    checksums = [
        f"{sha256(p)}  {p.relative_to(output).as_posix()}"
        for p in sorted(output.rglob("*"))
        if not (
            p.relative_to(output).parts[0] == "alpine"
            and p.relative_to(output).parts[2:3] == ("src",)
        )
        and p.is_file()
    ]
    (output / "SHA256SUMS").write_text("\n".join(checksums) + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--web", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image-archive", required=True, type=Path)
    parser.add_argument("--runtime-archive", required=True, type=Path)
    parser.add_argument("--candidate-receipt", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    collect(
        args.api,
        args.web,
        args.output,
        args.image_archive,
        args.runtime_archive,
        args.candidate_receipt,
        args.revision,
    )
