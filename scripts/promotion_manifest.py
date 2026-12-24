"""Promote only explicitly reviewed same-repository release bytes. No cross-run artifacts."""

import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from container_candidate import archive_configs, verify as verify_candidate
from verify_source_bundle import verify as verify_source

ROOT = Path(__file__).resolve().parents[1]
REPO = "WangJinyangX/ShopMate-AI"
SERVICES = ("api", "web")
VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
HEX = re.compile(r"[a-f0-9]{64}")
REV = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact(obj, keys):
    require(
        isinstance(obj, dict) and set(obj) == set(keys), "Unexpected manifest fields"
    )


def positive(value):
    return type(value) is int and value > 0


def match(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique_pairs)


def names(version):
    require(match(VERSION, version), "Invalid version")
    return {
        "sources": f"container-sources-{version}.tar.gz",
        "checksums": "SHA256SUMS",
        "receipt": "validated-runtime.json",
        "runtime": f"validated-images-{version}.tar.gz",
    }


def validate(data, version):
    exact(
        data,
        (
            "schema",
            "repository",
            "version",
            "sourceRevision",
            "sourceTree",
            "validationRun",
            "codeqlRun",
            "review",
            "artifacts",
            "candidateArchiveSha256",
            "candidateArchiveBytes",
            "images",
        ),
    )
    require(
        type(data["schema"]) is int
        and data["schema"] == 1
        and data["repository"] == REPO
        and data["version"] == version,
        "Wrong version or repository",
    )
    require(
        match(REV, data["sourceRevision"]) and match(REV, data["sourceTree"]),
        "Invalid source identity",
    )
    require(
        positive(data["validationRun"]) and positive(data["codeqlRun"]),
        "Invalid workflow identity",
    )
    review = data["review"]
    exact(
        review,
        (
            "sourceComplete",
            "actualCandidateVerified",
            "independentReview",
            "businessVerified",
            "aiVerified",
            "recoveryVerified",
            "acceptanceReceiptSha256",
        ),
    )
    require(
        all(review[k] is True for k in review if k != "acceptanceReceiptSha256")
        and match(HEX, review["acceptanceReceiptSha256"]),
        "Release review not complete",
    )
    asset_names = names(version)
    exact(data["artifacts"], asset_names)
    for key, asset in data["artifacts"].items():
        exact(asset, ("name", "bytes", "sha256"))
        require(
            asset["name"] == asset_names[key]
            and positive(asset["bytes"])
            and asset["bytes"] <= 2 * 1024**3
            and match(HEX, asset["sha256"]),
            "Invalid release asset identity",
        )
    require(
        match(DIGEST, data["candidateArchiveSha256"])
        and positive(data["candidateArchiveBytes"]),
        "Invalid runtime archive identity",
    )
    exact(data["images"], SERVICES)
    for image in data["images"].values():
        exact(image, ("configDigest", "runtimeConfigFingerprint", "orderedDiffIDs"))
        require(
            match(DIGEST, image["configDigest"])
            and match(DIGEST, image["runtimeConfigFingerprint"]),
            "Invalid image configuration",
        )
        layers = image["orderedDiffIDs"]
        require(
            isinstance(layers, list)
            and 0 < len(layers) <= 100
            and all(match(DIGEST, layer) for layer in layers),
            "Invalid image layers",
        )
    return data


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def manifest(version):
    names(version)
    relative = f"deploy/release/manifests/{version}.json"
    path = ROOT / relative
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 * 1024,
        "Reviewed manifest missing",
    )
    require(
        git("ls-files", "--error-unmatch", relative) == relative, "Manifest not tracked"
    )
    data = validate(parse(path.read_bytes()), version)
    source = data["sourceRevision"]
    head = git("rev-parse", "HEAD")
    require(
        os.environ.get("GITHUB_REPOSITORY") == REPO
        and os.environ.get("GITHUB_REF") == "refs/heads/main"
        and os.environ.get("GITHUB_SHA") == head
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
        "Only manual trusted main promotion",
    )
    require(
        git("rev-parse", f"{source}^{{tree}}") == data["sourceTree"]
        and git("rev-parse", f"refs/tags/{version}^{{commit}}") == source,
        "Tag/source tree mismatch",
    )
    subprocess.run(
        ["git", "-C", str(ROOT), "merge-base", "--is-ancestor", source, head],
        check=True,
    )
    require(
        git("diff", "--name-only", source, head).splitlines() == [relative]
        and git("status", "--porcelain") == "",
        "Only the reviewed promotion manifest may follow source",
    )
    return data


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def authenticated_open(request, timeout=30):
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)


def api(path):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            "User-Agent": "ShopMate-AI-review",
        },
    )
    with authenticated_open(request) as response:
        return parse(response.read())


def assert_run(run, number, source, workflow):
    require(
        run.get("id") == number
        and run.get("head_sha") == source
        and run.get("path") == workflow
        and run.get("event") == "push"
        and run.get("head_branch") == "main"
        and run.get("status") == "completed"
        and run.get("conclusion") == "success"
        and run.get("head_repository", {}).get("full_name") == REPO,
        "Required exact main workflow did not succeed",
    )


def assert_checks(checks, revision, *, require_pr_aggregate):
    required = {
        "Analyze (actions)",
        "Analyze (python)",
        "Analyze (javascript-typescript)",
        "frontend",
    }
    if require_pr_aggregate:
        required.add("CodeQL")
    require(
        isinstance(checks, list) and all(isinstance(c, dict) for c in checks),
        "Malformed checks",
    )
    current = [check for check in checks if check.get("name") in required]
    require(
        len(current) == len(required)
        and {check["name"] for check in current} == required
        and len({check.get("name") for check in checks}) == len(checks)
        and all(
            check.get("head_sha") == revision
            and check.get("status") == "completed"
            and check.get("conclusion") == "success"
            for check in checks
        ),
        "Required exact checks not successful",
    )


def assert_pr_record(pr, source, base, head, *, detail=False):
    require(
        isinstance(pr, dict) and positive(pr.get("number")), "Invalid associated PR"
    )
    pr_base, pr_head = pr.get("base"), pr.get("head")
    require(isinstance(pr_base, dict) and isinstance(pr_head, dict), "Missing PR refs")
    base_repo, head_repo = pr_base.get("repo"), pr_head.get("repo")
    require(
        isinstance(base_repo, dict) and isinstance(head_repo, dict),
        "Missing PR repositories",
    )
    require(
        pr.get("state") == "closed"
        and isinstance(pr.get("merged_at"), str)
        and bool(pr["merged_at"])
        and pr.get("merge_commit_sha") == source
        and pr_base.get("ref") == "main"
        and pr_base.get("sha") == base
        and base_repo.get("full_name") == REPO
        and pr_head.get("sha") == head
        and head_repo.get("full_name") == REPO
        and (not detail or pr.get("merged") is True),
        "Associated PR is not the exact merged same-repository source",
    )


def source_pr_head(source, source_tree):
    parents = git("rev-list", "--parents", "-n", "1", source).split()
    require(
        len(parents) == 3
        and parents[0] == source
        and len(set(parents)) == 3
        and all(match(REV, item) for item in parents),
        "Expected source to be an exact two-parent reviewed merge",
    )
    _, base, head = parents
    require(
        git("rev-parse", f"{head}^{{tree}}") == source_tree,
        "Reviewed PR tree differs from source",
    )
    prs = api(f"commits/{source}/pulls?per_page=100")
    require(
        isinstance(prs, list) and len(prs) == 1, "Ambiguous or missing merged source PR"
    )
    pr = prs[0]
    assert_pr_record(pr, source, base, head)
    detail = api(f"pulls/{pr['number']}")
    assert_pr_record(detail, source, base, head, detail=True)
    require(detail["number"] == pr["number"], "Associated PR identity changed")
    return head


def verify_checks(revision, *, require_pr_aggregate):
    checks = api(f"commits/{revision}/check-runs?per_page=100")
    require(
        isinstance(checks, dict) and isinstance(checks.get("check_runs"), list),
        "Incomplete check query",
    )
    require(
        checks.get("total_count") == len(checks["check_runs"]) <= 100,
        "Incomplete check query",
    )
    assert_checks(
        checks["check_runs"], revision, require_pr_aggregate=require_pr_aggregate
    )


def assert_release(release, data):
    require(
        release.get("tag_name") == data["version"]
        and release.get("draft") is False
        and release.get("prerelease") is True,
        "Expected public non-final prerelease",
    )
    for asset in data["artifacts"].values():
        found = [
            item
            for item in release.get("assets", [])
            if item.get("name") == asset["name"]
        ]
        require(
            len(found) == 1
            and found[0].get("state") == "uploaded"
            and found[0].get("size") == asset["bytes"],
            "Expected release asset missing or wrong size",
        )
        digest = found[0].get("digest")
        require(
            digest is None or digest == "sha256:" + asset["sha256"],
            "Release asset digest mismatch",
        )


def preflight(data):
    source = data["sourceRevision"]
    for key, workflow in (
        ("validationRun", ".github/workflows/validation.yml"),
        ("codeqlRun", ".github/workflows/codeql.yml"),
    ):
        number = data[key]
        assert_run(api(f"actions/runs/{number}"), number, source, workflow)
    # A main push has its own four checks; the aggregate CodeQL check is
    # produced for the actual PR head, not the resulting main merge commit.
    verify_checks(source, require_pr_aggregate=False)
    pr_head = source_pr_head(source, data["sourceTree"])
    verify_checks(pr_head, require_pr_aggregate=True)
    assert_release(api(f"releases/tags/{data['version']}"), data)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_asset(path, asset):
    require(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_size == asset["bytes"]
        and sha(path) == asset["sha256"],
        "Pinned release asset bytes differ",
    )


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(
            urllib.parse.urlsplit(newurl).scheme == "https", "Non-HTTPS asset redirect"
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(data, key, directory):
    asset = data["artifacts"][key]
    path = directory / asset["name"]
    url = (
        f"https://github.com/{REPO}/releases/download/{data['version']}/{asset['name']}"
    )
    opener = urllib.request.build_opener(HTTPSRedirect())
    request = urllib.request.Request(
        url, headers={"User-Agent": "ShopMate-AI-public-source-check"}
    )
    # No Authorization header, cookie or repository credential is sent to the public asset.
    with opener.open(request, timeout=120) as response, path.open("xb") as stream:
        count = 0
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            require(count <= asset["bytes"], "Release asset exceeded declared size")
            stream.write(chunk)
    verify_asset(path, asset)
    return path


def paths(data, directory):
    result = {
        key: directory / asset["name"] for key, asset in data["artifacts"].items()
    }
    return result


def verify_sources(data, assets):
    for key in ("sources", "checksums", "receipt"):
        verify_asset(assets[key], data["artifacts"][key])
    require(
        assets["checksums"].stat().st_size <= 4096, "Unexpected public checksum file"
    )
    expected = f"{data['artifacts']['sources']['sha256']}  {data['artifacts']['sources']['name']}"
    require(
        assets["checksums"].read_text(encoding="utf-8").splitlines() == [expected],
        "Public checksum file differs from trusted manifest",
    )
    require(
        assets["receipt"].stat().st_size <= 1024 * 1024,
        "Unexpected candidate receipt length",
    )
    raw = assets["receipt"].read_bytes()
    receipt = parse(raw)
    require(
        receipt.get("schema") == 1
        and receipt.get("revision") == data["sourceRevision"]
        and receipt.get("candidateArchiveSha256") == data["candidateArchiveSha256"]
        and set(receipt.get("images", {})) == set(SERVICES),
        "Wrong candidate receipt",
    )
    for service in SERVICES:
        require(
            all(
                receipt["images"][service].get(key) == value
                for key, value in data["images"][service].items()
            ),
            "Candidate receipt identity differs from manifest",
        )
    require(verify_source(assets["sources"]) > 0, "Empty corresponding sources")
    with tarfile.open(assets["sources"], "r:gz") as archive:
        member = archive.getmember("container-sources/candidate.json")
        require(
            member.isfile()
            and member.size == len(raw)
            and archive.extractfile(member).read() == raw,
            "Source package candidate receipt mismatch",
        )


def verify_runtime(data, runtime):
    require(
        runtime.stat().st_size == data["candidateArchiveBytes"]
        and "sha256:" + sha(runtime) == data["candidateArchiveSha256"],
        "Runtime archive bytes differ",
    )
    require(
        archive_configs(runtime)
        == {
            f"shopmate-ai-{service}:acceptance": data["images"][service]["configDigest"]
            for service in SERVICES
        },
        "Runtime archive image configs differ",
    )


def obtain(data, directory):
    directory.mkdir(exist_ok=False)
    assets = paths(data, directory)
    for key in ("sources", "checksums", "receipt"):
        download(data, key, directory)
    verify_sources(
        data, assets
    )  # Public corresponding sources must pass before retrieving runtime bytes.
    download(data, "runtime", directory)
    runtime = directory / "runtime.tar"
    count = 0
    with gzip.open(assets["runtime"], "rb") as inp, runtime.open("xb") as out:
        while chunk := inp.read(1024 * 1024):
            count += len(chunk)
            require(
                count <= data["candidateArchiveBytes"],
                "Expanded archive exceeded declared size",
            )
            out.write(chunk)
    verify_runtime(data, runtime)
    subprocess.run(["docker", "load", "-i", str(runtime)], check=True)
    verify_candidate(runtime, assets["receipt"], data["sourceRevision"])


def registry_absent(service, version, token, actor):
    name = f"wangjinyangx/shopmate-ai-{service}"
    query = urllib.parse.urlencode(
        {"scope": f"repository:{name}:pull,push", "service": "ghcr.io"}
    )
    basic = base64.b64encode(f"{actor}:{token}".encode()).decode()
    with authenticated_open(
        urllib.request.Request(
            f"https://ghcr.io/token?{query}",
            headers={"Authorization": "Basic " + basic},
        )
    ) as response:
        auth = parse(response.read())["token"]
    request = urllib.request.Request(
        f"https://ghcr.io/v2/{name}/manifests/{version}",
        headers={
            "Authorization": "Bearer " + auth,
            "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json",
        },
    )
    try:
        with authenticated_open(request):
            pass
    except urllib.error.HTTPError as error:
        require(error.code == 404, "Registry permission or manifest lookup failed")
        return
    raise ValueError("Versioned registry manifest already exists")


def publish(data, directory):
    preflight(data)
    assets = paths(data, directory)
    verify_sources(data, assets)
    verify_asset(assets["runtime"], data["artifacts"]["runtime"])
    runtime = directory / "runtime.tar"
    verify_runtime(data, runtime)
    verify_candidate(runtime, assets["receipt"], data["sourceRevision"])
    actor, token = os.environ["GITHUB_ACTOR"], os.environ["GH_TOKEN"]
    for service in SERVICES:
        registry_absent(service, data["version"], token, actor)
    with tempfile.TemporaryDirectory(prefix="shopmate-publish-") as config:
        env = {**os.environ, "DOCKER_CONFIG": config}
        subprocess.run(
            ["docker", "login", "ghcr.io", "--username", actor, "--password-stdin"],
            input=token,
            text=True,
            env=env,
            check=True,
        )
        try:
            for service in SERVICES:
                registry_absent(service, data["version"], token, actor)
                verify_candidate(runtime, assets["receipt"], data["sourceRevision"])
                source = f"shopmate-ai-{service}:acceptance"
                target = f"ghcr.io/wangjinyangx/shopmate-ai-{service}:{data['version']}"
                subprocess.run(["docker", "tag", source, target], env=env, check=True)
                subprocess.run(["docker", "push", target], env=env, check=True)
                result = subprocess.check_output(
                    [
                        "docker",
                        "image",
                        "inspect",
                        target,
                        "--format",
                        "{{json .RepoDigests}}",
                    ],
                    env=env,
                    text=True,
                )
                print(
                    json.dumps({"service": service, "registryDigests": parse(result)})
                )
        finally:
            subprocess.run(["docker", "logout", "ghcr.io"], env=env, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "obtain", "publish"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    data = manifest(args.version)
    if args.mode == "preflight":
        preflight(data)
    else:
        temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        directory = args.directory.resolve()
        require(
            directory.parent == temp and directory.name == "shopmate-reviewed-release",
            "Expected fresh runner temporary directory",
        )
        if args.mode == "obtain":
            obtain(data, directory)
        else:
            publish(data, directory)


if __name__ == "__main__":
    main()
