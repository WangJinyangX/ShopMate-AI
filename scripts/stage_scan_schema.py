"""Identity-bound Trivy inventory representation compatibility, not risk disposition.

Official Trivy package fields: https://github.com/aquasecurity/trivy/blob/v0.77.0/pkg/fanal/types/package.go
Debian version syntax: https://www.debian.org/doc/debian-policy/ch-controlfields.html#version
CycloneDX group/name: https://cyclonedx.org/docs/1.6/json/#components_items_group
Go PURL canonicalization: https://github.com/package-url/purl-spec/blob/main/docs/types/definitions/golang-definition.md

Only exact known, physically corroborated representations are projected in-memory.
Original reports, identities, all findings and hard-failure behavior remain intact.
"""

from collections import Counter, defaultdict
from pathlib import PurePosixPath
from urllib.parse import unquote
import re
import urllib.parse


def require(ok, category):
    if not ok:
        raise ValueError(category)


def one_component(sbom_by_purl, raw, result_type, canonical, uid_count):
    name = raw.get("Name")
    identifier = raw.get("Identifier") or {}
    uid = identifier.get("UID")
    purl = identifier.get("PURL")
    pid = raw.get("ID")
    layer = raw.get("Layer") or {}
    require(
        isinstance(uid, str)
        and re.fullmatch("[0-9a-f]{1,16}", uid) is not None
        and uid_count[uid] == 1,
        "package UID absent/ambiguous",
    )
    require(
        isinstance(purl, str)
        and purl
        and isinstance(pid, str)
        and pid
        and isinstance(name, str)
        and name,
        "package actual identity absent",
    )
    candidates = sbom_by_purl.get(purl, [])
    require(len(candidates) == 1, "package PURL not unique in SBOM")
    component = candidates[0]
    require(
        component.get("purl") == component.get("bom-ref") == purl
        and component.get("name") == name
        and component.get("version") == canonical,
        "package SBOM coordinate mismatch",
    )
    for k, expected in (
        ("PkgID", pid),
        ("PkgType", result_type),
        ("LayerDiffID", layer.get("DiffID")),
        ("LayerDigest", layer.get("Digest")),
    ):
        values = [
            p.get("value")
            for p in component.get("properties", [])
            if p.get("name") == "aquasecurity:trivy:" + k
        ]
        require(
            values == [expected] and isinstance(expected, str) and bool(expected),
            "package SBOM property mismatch",
        )
    for k in ("DiffID", "Digest"):
        require(
            re.fullmatch(r"sha256:[0-9a-f]{64}", layer.get(k, "")) is not None,
            "package layer missing",
        )
    # Trivy CDX carries PURL/BOMRef, PkgID and layer; raw UID remains the unique source identifier, not a forged CDX field.
    return {
        "rawUID": uid,
        "rawPURL": purl,
        "rawPkgID": pid,
        "rawName": name,
        "rawVersionPresent": "Version" in raw,
        "rawVersion": raw.get("Version"),
        "rawRelease": raw.get("Release"),
        "rawEpoch": raw.get("Epoch"),
        "rawRelationship": raw.get("Relationship"),
        "rawLayerDiffID": layer["DiffID"],
        "rawLayerDigest": layer["Digest"],
        "canonicalCDXVersion": canonical,
        "actualCDXBOMRef": component["bom-ref"],
        "actualCDXType": result_type,
        "actualUIDUniqueInRaw": True,
        "actualCDXPURLPkgIDLayerMatched": True,
    }


def normalize_packages(report, sbom):
    results = report.get("Results")
    require(isinstance(results, list), "missing results")
    packages = [
        p
        for r in results
        if r.get("Target") and r.get("Class") in ("os-pkgs", "lang-pkgs")
        for p in r.get("Packages") or []
    ]
    counts = Counter((p.get("Identifier") or {}).get("UID") for p in packages)
    by = {}
    for c in sbom.get("components", []):
        by.setdefault(c.get("purl"), []).append(c)
    derived = []
    proof = []
    for result in results:
        if not (
            result.get("Target") and result.get("Class") in ("os-pkgs", "lang-pkgs")
        ):
            derived.append(result)
            continue
        out = []
        for package in result.get("Packages") or []:
            # Known Trivy gobinary root can have omitempty Version. It is *not* attributed a synthetic version.
            if "Version" not in package:
                require(
                    result.get("Class") == "lang-pkgs"
                    and result.get("Type") == "gobinary"
                    and package.get("Relationship") == "root"
                    and package.get("ID") == package.get("Name"),
                    "unsupported versionless component",
                )
                purl = (package.get("Identifier") or {}).get("PURL")
                require(
                    isinstance(purl, str)
                    and purl.startswith("pkg:golang/")
                    and not any(c in purl for c in ("@", "?", "#"))
                    and urllib.parse.unquote(purl[len("pkg:golang/") :])
                    == package.get("Name"),
                    "invalid versionless gobinary root PURL",
                )
                binding = one_component(by, package, "gobinary", None, counts)
                proof.append(
                    {"reason": "official-unversioned-gobinary-root", **binding}
                )
                out.append({**package, "Version": None})
                continue
            # Debian control version is [epoch:]upstream_version[-debian_revision]. Only this known exact OS shape is normalized.
            if (
                result.get("Class") == "os-pkgs"
                and result.get("Type") == "debian"
                and (package.get("Release") or package.get("Epoch"))
            ):
                osmeta = (report.get("Metadata") or {}).get("OS") or {}
                require(
                    osmeta.get("Family") == "debian"
                    and isinstance(osmeta.get("Name"), str),
                    "Debian package wrong actual OS",
                )
                version = package["Version"]
                release = package.get("Release", "")
                epoch = package.get("Epoch", 0)
                name = package.get("Name")
                arch = package.get("Arch")
                require(
                    isinstance(version, str)
                    and re.fullmatch(r"[0-9][A-Za-z0-9.+:~\-]*", version) is not None
                    and isinstance(release, str)
                    and (
                        release == ""
                        or re.fullmatch(r"[A-Za-z0-9.+~]+", release) is not None
                    )
                    and type(epoch) is int
                    and epoch >= 0
                    and isinstance(name, str)
                    and name
                    and isinstance(arch, str)
                    and arch,
                    "invalid Debian version fields",
                )
                no_epoch = version + ("-" + release if release else "")
                full = (str(epoch) + ":" if epoch else "") + no_epoch
                require(
                    package.get("ID") == name + "@" + full,
                    "Debian raw ID does not bind full version",
                )
                purl = (package.get("Identifier") or {}).get("PURL")
                require(
                    isinstance(purl, str)
                    and purl.startswith("pkg:deb/debian/")
                    and "#" not in purl
                    and purl.count("?") == 1,
                    "Debian package PURL invalid",
                )
                base, qual = purl.split("?", 1)
                require(base.count("@") == 1, "Debian package PURL invalid")
                pn, pv = base.rsplit("@", 1)
                require(
                    urllib.parse.unquote(pn[len("pkg:deb/debian/") :]) == name
                    and urllib.parse.unquote(pv) == no_epoch,
                    "Debian PURL version/name mismatch",
                )
                try:
                    params = urllib.parse.parse_qs(
                        qual, strict_parsing=True, keep_blank_values=True
                    )
                except ValueError:
                    raise ValueError("invalid Debian PURL qualifiers") from None
                expected = {"arch": [arch], "distro": ["debian-" + osmeta["Name"]]}
                if epoch:
                    expected["epoch"] = [str(epoch)]
                require(params == expected, "Debian PURL qualifiers mismatch")
                binding = one_component(by, package, "debian", full, counts)
                proof.append(
                    {"reason": "official-Debian-version-release-epoch", **binding}
                )
                out.append({**package, "Version": full})
                continue
            out.append(package)
        derived.append({**result, "Packages": out} if "Packages" in result else result)
    return {**report, "Results": derived}, proof


def compatible_findings(original, report, sbom, src, consumers):
    normalized, _ = normalize_packages(report, sbom)
    # Original identity, OS/language coverage, SBOM, all five vulnerability severities and secret counting remain exactly active.
    return original(normalized, sbom, src, consumers)


def prop_values(component, key):
    return [
        p.get("value")
        for p in component.get("properties", [])
        if p.get("name") == "aquasecurity:trivy:" + key
    ]


def normalize_scoped_npm(report, sbom):
    results = report.get("Results")
    components = sbom.get("components")
    require(
        isinstance(results, list) and isinstance(components, list),
        "actual report inventory missing",
    )
    scoped = [
        p
        for row in results
        if row.get("Target")
        and row.get("Class") == "lang-pkgs"
        and row.get("Type") == "node-pkg"
        for p in row.get("Packages") or []
        if isinstance(p.get("Name"), str) and p["Name"].startswith("@")
    ]
    candidates = defaultdict(list)
    refs = Counter(c.get("bom-ref") for c in components)
    for i, c in enumerate(components):
        purl = c.get("purl")
        if (
            isinstance(purl, str)
            and purl.startswith("pkg:npm/")
            and unquote(purl[8:]).startswith("@")
        ):
            candidates[purl].append((i, c))
    uids = Counter((p.get("Identifier") or {}).get("UID") for p in scoped)
    projection = {}
    proof = []
    for p in scoped:
        identifier = p.get("Identifier") or {}
        uid = identifier.get("UID")
        purl = identifier.get("PURL")
        name = p["Name"]
        version = p.get("Version")
        pid = p.get("ID")
        path = p.get("FilePath")
        layer = p.get("Layer") or {}
        require(
            isinstance(uid, str)
            and re.fullmatch("[0-9a-f]{1,16}", uid) is not None
            and uids[uid] == 1,
            "scoped npm raw UID missing or ambiguous",
        )
        require(
            re.fullmatch(r"@[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", name) is not None
            and isinstance(version, str)
            and re.fullmatch(r"[A-Za-z0-9.+_-]+", version) is not None
            and pid == name + "@" + version,
            "scoped npm raw identity invalid",
        )
        group, basename = name.split("/")
        require(
            isinstance(purl, str)
            and purl.startswith("pkg:npm/%40")
            and not any(x in purl for x in ("?", "#"))
            and unquote(purl[8:]) == pid,
            "scoped npm PURL mismatch",
        )
        require(
            isinstance(path, str)
            and path
            and not path.startswith("/")
            and "\\" not in path
            and all(x not in ("", ".", "..") for x in path.split("/"))
            and PurePosixPath(path).name == "package.json",
            "scoped npm file identity invalid",
        )
        require(
            all(
                re.fullmatch(r"sha256:[0-9a-f]{64}", str(layer.get(k))) is not None
                for k in ("DiffID", "Digest")
            ),
            "scoped npm layer missing",
        )
        matches = []
        for i, c in candidates.get(purl, []):
            if (
                c.get("group") == group
                and c.get("name") == basename
                and c.get("version") == version
                and all(
                    prop_values(c, k) == [v]
                    for k, v in (
                        ("PkgID", pid),
                        ("PkgType", "node-pkg"),
                        ("FilePath", path),
                        ("LayerDiffID", layer["DiffID"]),
                        ("LayerDigest", layer["Digest"]),
                    )
                )
            ):
                matches.append((i, c))
        require(len(matches) == 1, "scoped npm component absent or ambiguous")
        i, c = matches[0]
        ref = c.get("bom-ref")
        require(
            i not in projection
            and isinstance(ref, str)
            and refs[ref] == 1
            and (
                ref == purl
                or re.fullmatch(
                    r"[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                    ref,
                )
                is not None
            ),
            "scoped npm physical BOM reference reused or invalid",
        )
        projection[i] = {**c, "name": name}
        proof.append(
            {
                "rawUID": uid,
                "rawPURL": purl,
                "rawPkgID": pid,
                "rawScopedName": name,
                "rawVersion": version,
                "rawPackageJsonPath": path,
                "rawLayerDiffID": layer["DiffID"],
                "rawLayerDigest": layer["Digest"],
                "CDXOriginalGroup": group,
                "CDXOriginalName": basename,
                "CDXBOMRef": ref,
                "exactUniquePhysicalIdentityMatched": True,
            }
        )
    require(
        set(projection) == {i for lst in candidates.values() for i, _ in lst},
        "scoped npm CDX roster not exactly matched",
    )
    return {
        **sbom,
        "components": [projection.get(i, c) for i, c in enumerate(components)],
    }, proof


def need(ok, category):
    if not ok:
        raise ValueError(category)


def verified_go_case_coverage(report, sbom, inventory, original_actual_packages):
    baseline = original_actual_packages(report)
    required = {(r["kind"], r["name"], r["version"]) for r in inventory.values()}
    missing = required - baseline
    if not missing:
        return baseline, []
    raw = [
        p
        for r in report.get("Results", [])
        if r.get("Class") == "lang-pkgs"
        and r.get("Target")
        and r.get("Type") == "gobinary"
        for p in r.get("Packages") or []
    ]
    uidcounts = Counter((p.get("Identifier") or {}).get("UID") for p in raw)
    by = defaultdict(list)
    components = defaultdict(list)
    refs = Counter(c.get("bom-ref") for c in sbom.get("components", []))
    proof = []
    for p in raw:
        by[(p.get("Identifier") or {}).get("PURL")].append(p)
    for c in sbom.get("components", []):
        components[c.get("purl")].append(c)
    for kind, name, version in sorted(missing):
        need(
            kind == "golang"
            and isinstance(name, str)
            and re.fullmatch(r"github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+", name)
            is not None
            and name != name.lower()
            and not any(x in (".", "..", "") for x in name.split("/"))
            and isinstance(version, str)
            and re.fullmatch(r"v[0-9][A-Za-z0-9.+_-]*", version) is not None,
            "not exact known Go case representation",
        )
        canonical = ("golang", name.lower(), version)
        need(
            canonical in baseline and canonical not in required,
            "canonical Go identity absent or case collision",
        )
        purl = "pkg:golang/" + name.lower() + "@" + version
        rows = by.get(purl, [])
        need(
            len(rows) == 1 and len(components.get(purl, [])) == 1,
            "case-preserving Go PURL not unique",
        )
        p = rows[0]
        c = components[purl][0]
        identifier = p.get("Identifier") or {}
        uid = identifier.get("UID")
        layer = p.get("Layer") or {}
        pid = name + "@" + version
        need(
            p.get("Name") == c.get("name") == name
            and p.get("Version") == c.get("version") == version
            and p.get("ID") == pid
            and c.get("purl") == c.get("bom-ref") == purl
            and refs[purl] == 1,
            "original Go package case identity mismatch",
        )
        need(
            isinstance(uid, str)
            and re.fullmatch(r"[0-9a-f]{1,16}", uid) is not None
            and uidcounts[uid] == 1,
            "Go package UID absent or ambiguous",
        )
        need(
            all(
                re.fullmatch(r"sha256:[0-9a-f]{64}", str(layer.get(k))) is not None
                for k in ("DiffID", "Digest")
            ),
            "case-preserving Go layer absent",
        )
        for k, v in (
            ("PkgID", pid),
            ("PkgType", "gobinary"),
            ("LayerDiffID", layer["DiffID"]),
            ("LayerDigest", layer["Digest"]),
        ):
            need(
                [
                    a.get("value")
                    for a in c.get("properties", [])
                    if a.get("name") == "aquasecurity:trivy:" + k
                ]
                == [v],
                "case-preserving Go physical SBOM mismatch",
            )
        proof.append(
            {
                "actualRequiredName": name,
                "actualVersion": version,
                "rawName": p["Name"],
                "rawPkgID": p["ID"],
                "rawUID": uid,
                "rawCanonicalPURL": purl,
                "rawLayerDiffID": layer["DiffID"],
                "rawLayerDigest": layer["Digest"],
                "actualCDXName": c["name"],
                "actualCDXBOMRef": c["bom-ref"],
                "canonicalPURLLowercaseOnly": True,
                "exactPhysicalCaseMatched": True,
            }
        )
    return baseline | missing, proof


def normalize_maven_artifact_names(report, sbom):
    """Join Maven group/name only for the same actual Trivy JAR identity."""
    components = sbom.get("components")
    results = report.get("Results")
    require(
        isinstance(components, list) and isinstance(results, list),
        "missing JAR inventory",
    )
    jars = [
        p
        for row in results
        if row.get("Target")
        and row.get("Class") == "lang-pkgs"
        and row.get("Type") == "jar"
        for p in row.get("Packages") or []
        if isinstance(p.get("Name"), str) and ":" in p["Name"]
    ]
    uids = Counter((p.get("Identifier") or {}).get("UID") for p in jars)
    refs = Counter(c.get("bom-ref") for c in components)
    projection = {}
    proof = []
    for p in jars:
        ident = p.get("Identifier") or {}
        group, name = p["Name"].split(":", 1)
        version = p.get("Version")
        uid, purl = ident.get("UID"), ident.get("PURL")
        path, layer = p.get("FilePath"), p.get("Layer") or {}
        require(
            all(
                re.fullmatch(r"[A-Za-z0-9_.+-]+", str(x))
                for x in (group, name, version)
            )
            and isinstance(uid, str)
            and re.fullmatch(r"[0-9a-f]{1,16}", uid)
            and uids[uid] == 1
            and purl == f"pkg:maven/{group}/{name}@{version}"
            and isinstance(path, str)
            and all(x not in ("", ".", "..") for x in path.split("/"))
            and "\\" not in path
            and path.endswith(".jar")
            and all(
                re.fullmatch(r"sha256:[0-9a-f]{64}", str(layer.get(k)))
                for k in ("Digest", "DiffID")
            ),
            "Maven JAR identity differs",
        )
        matches = [
            (i, c)
            for i, c in enumerate(components)
            if c.get("purl") == purl
            and (c.get("group"), c.get("name"), c.get("version"))
            == (group, name, version)
            and all(
                prop_values(c, k) == [v]
                for k, v in (
                    ("PkgType", "jar"),
                    ("FilePath", path),
                    ("LayerDigest", layer["Digest"]),
                    ("LayerDiffID", layer["DiffID"]),
                )
            )
        ]
        require(len(matches) == 1, "Maven JAR component absent or ambiguous")
        index, original = matches[0]
        bomref = original.get("bom-ref")
        require(
            index not in projection
            and isinstance(bomref, str)
            and refs[bomref] == 1
            and (
                bomref == purl
                or re.fullmatch(
                    r"[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                    bomref,
                )
            ),
            "Maven JAR BOM reference reused or invalid",
        )
        projection[index] = {**original, "name": p["Name"]}
        proof.append(
            {
                "rawUID": uid,
                "rawPURL": purl,
                "rawName": p["Name"],
                "rawVersion": version,
                "rawFilePath": path,
                "rawLayerDigest": layer["Digest"],
                "rawLayerDiffID": layer["DiffID"],
                "CDXBOMRef": bomref,
                "CDXOriginalGroup": group,
                "CDXOriginalName": name,
            }
        )
    return {
        **sbom,
        "components": [projection.get(i, c) for i, c in enumerate(components)],
    }, proof
