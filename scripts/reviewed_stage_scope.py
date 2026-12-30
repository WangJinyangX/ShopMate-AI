"""Strict review of measured originals, never rewrite raw findings or silently accept unknowns.

An independent acceptance reviewer supplies the exact reviewed dossier SHA256.
This binds the review of actual candidate identities and all evidence, not an
unverified boolean in the local file. Original counts remain original counts.
"""

from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def npm_package_binding(result, vulnerability):
    """Bind a finding to a single physical package, not only its coordinate."""
    ident = vulnerability.get("PkgIdentifier") or {}
    uid, purl = ident.get("UID"), ident.get("PURL")
    path = vulnerability.get("PkgPath")
    layer = vulnerability.get("Layer") or {}
    if not all(isinstance(v, str) and v for v in (uid, purl, path)):
        return None
    candidates = [
        p
        for p in result.get("Packages") or []
        if (p.get("Identifier") or {}).get("UID") == uid
    ]
    if len(candidates) != 1:
        return None
    pkg = candidates[0]
    if (
        (pkg.get("Identifier") or {}).get("PURL") != purl
        or pkg.get("ID") != vulnerability.get("PkgID")
        or pkg.get("Name") != vulnerability.get("PkgName")
        or pkg.get("Version") != vulnerability.get("InstalledVersion")
        or pkg.get("FilePath") != path
        or pkg.get("Layer") != layer
        or not all(isinstance(layer.get(k), str) for k in ("Digest", "DiffID"))
    ):
        return None
    return [
        vulnerability.get("PkgName"),
        vulnerability.get("InstalledVersion"),
        vulnerability.get("PkgID"),
        purl,
        uid,
        hashlib.sha256(path.encode()).hexdigest(),
        layer["Digest"],
        layer["DiffID"],
    ]


def stock_scope_matches(original, image, policy):
    binding = original.get("npmPackageBinding")
    return (
        original["targetSHA256"] == policy["stockTargetSHA256"]
        and binding in policy["stockPackageBindings"]
        and tuple(binding[-2:])
        in zip(image["orderedPackedLayers"], image["orderedDiffIDs"])
    )


def supplemental_dispositions(key, finding, roles, vendor_rows, admitted):
    result = []
    if key in vendor_rows:
        scope = admitted.get((*key, finding["id"], finding["modified"]))
        need(
            scope is not None and scope[1] == vendor_rows[key],
            "Unreviewed actual compiler vendor finding",
        )
        result.append(scope[0])
    # A compiler-vendor disposition never covers a separate application role.
    if key in roles:
        fact = roles[key]
        need(
            not fact["sourceArchive"]
            and not fact["extracted"]
            and not fact["compiledPackages"]
            and not fact["testGraphPackages"]
            and not fact["linked"],
            "Actual downloaded or used Go source has unresolved advisory",
        )
        result.append(
            "selected-metadata-only" if fact["selected"] else "historical-metadata-only"
        )
    need(result, "Unidentified supplemental Go advisory role")
    return result


def raw_occurrences(report):
    findings = []
    counts = {k: 0 for k in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL", "Secrets")}
    for ri, result in enumerate(report["Results"]):
        target = result.get("Target") or ""
        need(isinstance(target, str), "Invalid raw target")
        for vi, v in enumerate(result.get("Vulnerabilities") or []):
            severity = v.get("Severity")
            need(
                severity in counts and severity != "Secrets",
                "Invalid raw vulnerability severity",
            )
            fields = {
                "kind": "vuln",
                "result": ri,
                "ordinal": vi,
                "resultType": result.get("Type"),
                "targetSHA256": hashlib.sha256(target.encode()).hexdigest(),
                "name": v.get("PkgName"),
                "version": v.get("InstalledVersion"),
                "id": v.get("VulnerabilityID"),
                "fixed": v.get("FixedVersion") or "",
                "severity": severity,
                "modified": v.get("LastModifiedDate"),
            }
            need(
                all(
                    isinstance(fields[k], str) and fields[k]
                    for k in ("name", "version", "id")
                ),
                "Unidentified original finding",
            )
            counts[severity] += 1
            finding = {**fields, "fingerprint": digest(fields)}
            if result.get("Type") == "node-pkg":
                finding["npmPackageBinding"] = npm_package_binding(result, v)
            findings.append(finding)
        for si, v in enumerate(result.get("Secrets") or []):
            fields = {
                "kind": "secret",
                "result": ri,
                "ordinal": si,
                "targetSHA256": hashlib.sha256(target.lstrip("/").encode()).hexdigest(),
                "rule": v.get("RuleID"),
                "severity": v.get("Severity"),
                "start": v.get("StartLine"),
                "end": v.get("EndLine"),
            }
            need(
                fields["severity"] in counts
                and fields["severity"] != "Secrets"
                and isinstance(fields["rule"], str)
                and type(fields["start"]) is int
                and type(fields["end"]) is int,
                "Unidentified original secret finding",
            )
            counts["Secrets"] += 1
            findings.append({**fields, "fingerprint": digest(fields)})
    return findings, counts


class ReviewedStageScope:
    def __init__(
        self, root, revision, tree, database_sha, dossier_sha, note, load, graph, rows
    ):
        self.note = note
        self.load = load
        self.graph = graph
        self.by_role = {label: row for row in rows for label in row["consumers"]}
        self.used = set()
        self.used_evidence = set()
        self.policy = json.loads(
            Path(__file__).with_name("reviewed-stage-policy.json").read_bytes()
        )
        self.dossier = None
        self.pending = {}
        self.observations = {}
        self.repairs = []
        if dossier_sha is None:
            return
        need(
            re.fullmatch(r"[0-9a-f]{64}", dossier_sha)
            and note("reviewed-stage-scope.json") == dossier_sha,
            "Reviewed disposition identity differs",
        )
        doc = load("reviewed-stage-scope.json")
        need(
            set(doc)
            == {"revision", "tree", "databaseSnapshotSha256", "evidenceFiles", "rows"}
            and doc["revision"] == revision
            and doc["tree"] == tree
            and doc["databaseSnapshotSha256"] == database_sha,
            "Wrong reviewed candidate scope",
        )
        self.dossier = doc
        self.evidence = doc["evidenceFiles"]
        need(
            isinstance(self.evidence, dict) and self.evidence,
            "Missing independent review evidence",
        )
        for path, h in self.evidence.items():
            p = PurePosixPath(path)
            need(
                path.startswith("reviewed-scope-materials/")
                and p.as_posix() == path
                and not p.is_absolute()
                and ".." not in p.parts
                and re.fullmatch(r"[0-9a-f]{64}", h)
                and note(path) == h,
                "Wrong reviewed evidence file",
            )
        for entry in doc["rows"]:
            roles = tuple(entry["consumers"])
            need(roles not in self.pending, "Duplicate reviewed scan scope")
            self.pending[roles] = entry

    def approved_evidence(self, refs, required=()):
        need(
            isinstance(refs, list)
            and refs
            and len(set(refs)) == len(refs)
            and all(x in self.evidence for x in refs),
            "Missing exact reviewed finding evidence",
        )
        need(
            set(required) <= {self.evidence[x] for x in refs},
            "Missing expected independently reviewed material",
        )
        self.used_evidence.update(refs)

    def supplemental(self, entry, row, receipt):
        p = self.policy
        x = entry.get("goSupplemental")
        need(
            isinstance(x, dict)
            and set(x)
            == {
                "officialReceipt",
                "vendorReceipt",
                "vendorOfficialDetails",
                "reviewEvidence",
            },
            "Missing actual Go supplemental coverage",
        )
        self.approved_evidence(
            x["reviewEvidence"],
            [
                p["goSupplementEvidenceSHA256"],
                p["goVendorEvidenceSHA256"],
                p["goVendorOfficialDetailsSHA256"],
            ],
        )
        need(
            self.evidence.get(x["officialReceipt"]) == p["goSupplementEvidenceSHA256"]
            and self.evidence.get(x["vendorReceipt"]) == p["goVendorEvidenceSHA256"]
            and self.evidence.get(x["vendorOfficialDetails"])
            == p["goVendorOfficialDetailsSHA256"],
            "Wrong reviewed official Go supplemental evidence",
        )
        official = self.load(x["officialReceipt"])
        vendor = self.load(x["vendorReceipt"])
        details = self.load(x["vendorOfficialDetails"])
        all_official_hashes = {
            f["sha256"]
            for pair in official["queryResponseReceipts"]
            for f in (pair["query"], pair["response"])
        } | {f["sha256"] for f in details["officialHTTPReceipts"]}
        self.approved_evidence(x["reviewEvidence"], all_official_hashes)
        need(
            vendor["officialCurrentVendorDetailsSHA256"]
            == p["goVendorOfficialDetailsSHA256"]
            and vendor["actualRawAdvisoryOccurrences"] == 20,
            "Wrong official physical vendor scope",
        )
        need(
            official["allPagesComplete"] is True
            and official["allHTTP200"] is True
            and official["exactActualUncoveredCoordinatesQueried"] == 564,
            "Incomplete official Go supplemental query",
        )
        known = {(v["name"], v["version"]): v["advisories"] for v in official["rows"]}
        need(len(known) == 564, "Duplicate official query coordinates")
        admitted = {
            (a, b, c, d): (e, f) for a, b, c, d, e, f in p["goVendorOccurrences"]
        }
        vendor_rows = {
            (v["name"], v["version"]): v["manifests"] for v in receipt["compilerVendor"]
        }
        roles = {(v["name"], v["version"]): v for v in receipt["roles"]}
        required = row["actualPackages"]["supplementalRequiredCoordinates"]
        need(
            receipt["toolchain"]["GOVERSION"] == "go1.27.5",
            "Changed official compiler toolchain",
        )
        totals = Counter()
        for kind, name, version in required:
            key = (name, version)
            need(kind == "golang" and key in known, "Unqueried actual Go input")
            for finding in known[key]:
                totals.update(
                    supplemental_dispositions(
                        key, finding, roles, vendor_rows, admitted
                    )
                )
            totals["official-coordinates"] += 1
        need(
            totals["official-coordinates"] == len(required),
            "Incomplete Go supplemental coverage",
        )
        return dict(totals)

    def review(self, row, report, counts, go_receipt=None):
        roles = tuple(row["consumers"])
        need(len(roles) == 1, "Unreviewed combined scan scope")
        role = roles[0]
        findings, recomputed = raw_occurrences(report)
        need(recomputed == counts, "Original finding count differs")
        self.observations[role] = findings
        needs = bool(findings or row["status"] != "measured")
        if not needs:
            need(
                roles not in self.pending, "Unexpected review for empty measured scope"
            )
            return {"originalCounts": counts, "reviewedFindings": 0}
        need(
            self.dossier is not None and roles in self.pending,
            "Actual findings or missing coverage need independent review",
        )
        entry = self.pending[roles]
        self.used.add(roles)
        expected_fields = {
            "consumers",
            "configDigest",
            "descriptorRoot",
            "archiveSha256",
            "rawSha256",
            "status",
            "rawCounts",
            "findingDispositions",
        }
        if row["status"] == "image_measured_supplemental_required":
            expected_fields.add("goSupplemental")
        if row["status"] == "not_completed":
            expected_fields.add("supplementalEvidence")
        need(set(entry) == expected_fields, "Unexpected reviewed stage fields")
        im = row["image"]
        need(
            entry["configDigest"] == im["configDigest"]
            and entry["descriptorRoot"] == im["descriptorRoot"]
            and entry["archiveSha256"] == im["archiveSha256"]
            and entry["rawSha256"] == row["rawSha256"]
            and entry["status"] == row["status"]
            and entry["rawCounts"] == counts,
            "Reviewed findings bound to wrong actual image",
        )
        p = self.policy
        dispositions = entry["findingDispositions"]
        choices = {v["fingerprint"]: v for v in dispositions}
        need(
            len(choices) == len(dispositions) == len(findings)
            and set(choices) == {v["fingerprint"] for v in findings},
            "Unreviewed or extra raw finding",
        )
        go_summary = None
        if row["status"] == "image_measured_supplemental_required":
            need(
                role == "edge:stage" and go_receipt is not None,
                "Unsupported incomplete image scope",
            )
            go_summary = self.supplemental(entry, row, go_receipt)
        elif row["status"] == "not_completed":
            need(
                role == p["s3Role"]
                and im["descriptorRoot"] == p["s3Root"]
                and im["configDigest"] == p["s3Config"]
                and im["archiveSha256"] == p["s3Archive"]
                and row["rawSha256"] == p["s3RawSHA256"]
                and row.get("failureCategory") == "ValueError"
                and not counts["Secrets"],
                "Unsupported scan does not match independently reviewed internal fixture",
            )
            self.approved_evidence(
                entry["supplementalEvidence"], p["s3SupplementEvidenceSHA256"]
            )
        else:
            need(row["status"] == "measured", "Unknown original measurement status")
        stock = []
        for original in findings:
            choice = choices[original["fingerprint"]]
            decision = choice["decision"]
            refs = choice["evidence"]
            choice_fields = {"fingerprint", "decision", "evidence"}
            if decision == "reviewed-public-source-fixture":
                choice_fields.add("publicMemberSHA256")
            if decision in (
                "repaired-actual-descendant",
                "replaced-original-caddy-binary",
            ):
                choice_fields.add("repairs")
            need(set(choice) == choice_fields, "Unexpected reviewed finding fields")
            self.approved_evidence(refs)
            if original["kind"] == "secret":
                identity = [
                    original[k]
                    for k in ("targetSHA256", "rule", "severity", "start", "end")
                ]
                known = [
                    x for x in p["publicFixtureMaterials"] if x["identity"] == identity
                ]
                need(
                    role == "edge:stage"
                    and decision == "reviewed-public-source-fixture"
                    and len(known) == 1
                    and go_receipt is not None,
                    "Unresolved actual secret match",
                )
                member = known[0]
                actual = [
                    r
                    for r in go_receipt["roles"]
                    if (r["name"], r["version"])
                    == (member["module"], member["version"])
                ]
                need(
                    len(actual) == 1
                    and actual[0]["sourceArchive"]
                    and actual[0]["extracted"]
                    and actual[0]["physicalFiles"][".zip"]["sha256"]
                    == member["zipSHA256"]
                    and choice["publicMemberSHA256"] == member["memberSHA256"],
                    "Public fixture actual module identity differs",
                )
                self.approved_evidence(refs, [p["publicFixtureEvidenceSHA256"]])
            elif decision == "reviewed-stock-cli-no-compatible":
                identity = [
                    original[k]
                    for k in ("name", "version", "id", "fixed", "severity", "modified")
                ]
                need(
                    role in p["stockRoles"]
                    and original["resultType"] == "node-pkg"
                    and identity in p["stockFindings"]
                    and stock_scope_matches(original, im, p),
                    "Unreviewed stock npm finding",
                )
                self.approved_evidence(
                    refs, [p["stockEvidenceSHA256"], p["stockPhysicalEvidenceSHA256"]]
                )
                stock.append(identity)
            elif decision == "reviewed-internal-s3mock":
                need(
                    role == p["s3Role"] and row["status"] == "not_completed",
                    "Wrong internal helper role",
                )
                self.approved_evidence(refs, p["s3SupplementEvidenceSHA256"])
            elif decision in (
                "repaired-actual-descendant",
                "replaced-original-caddy-binary",
            ):
                if role.startswith("original-base:"):
                    base = role.split(":", 1)[1]
                    expected = {
                        service + ":" + side
                        for service, parts in self.graph["services"].items()
                        for side, key in (
                            ("stage", "stageBase"),
                            ("final", "finalBase"),
                        )
                        if parts[key] == base
                    }
                elif role.startswith("protocol-test-sidecar:axllent/mailpit@"):
                    expected = {"protocol-test-maintained:mailpit"}
                else:
                    expected = set()
                repairs = choice["repairs"]
                need(
                    expected
                    and len(repairs) == len(expected)
                    and {v["descendantRole"] for v in repairs} == expected,
                    "Missing actual repaired descendant",
                )
                for proof in repairs:
                    fields = {
                        "descendantRole",
                        "descendantConfigDigest",
                        "descendantArchiveSHA256",
                        "package",
                        "originalVersion",
                    }
                    if decision == "repaired-actual-descendant":
                        fields.update(
                            {
                                "fixedVersion",
                                "actualNativeComparison",
                                "actualNativeExit",
                                "actualDescendantVersion",
                            }
                        )
                    else:
                        fields.update({"originalBinarySHA256", "replacedBinarySHA256"})
                    need(set(proof) == fields, "Unexpected repair scope fields")
                    target = proof["descendantRole"]
                    need(target in self.by_role, "Wrong actual repaired descendant")
                    dest = self.by_role[target]["image"]
                    need(
                        proof["descendantConfigDigest"] == dest["configDigest"]
                        and proof["descendantArchiveSHA256"] == dest["archiveSha256"]
                        and proof["package"] == original["name"]
                        and proof["originalVersion"] == original["version"],
                        "Wrong repair actual identity",
                    )
                    if decision == "repaired-actual-descendant":
                        need(
                            original["resultType"] == "alpine"
                            and proof["fixedVersion"]
                            in [v.strip() for v in original["fixed"].split(",")]
                            and proof["fixedVersion"]
                            and proof["actualNativeComparison"] in ("=", ">")
                            and proof["actualNativeExit"] == 0
                            and isinstance(proof["actualDescendantVersion"], str)
                            and proof["actualDescendantVersion"],
                            "Unproven native fix threshold",
                        )
                    else:
                        need(
                            role.startswith("original-base:caddy:")
                            and original["resultType"] == "gobinary"
                            and target == "edge:final"
                            and all(
                                re.fullmatch(r"[0-9a-f]{64}", proof[k])
                                for k in (
                                    "originalBinarySHA256",
                                    "replacedBinarySHA256",
                                )
                            )
                            and proof["originalBinarySHA256"]
                            != proof["replacedBinarySHA256"],
                            "Unproven original Caddy replacement",
                        )
                    self.repairs.append((target, original))
            else:
                raise ValueError("Unresolved original vulnerability")
        if stock:
            need(
                Counter(map(tuple, stock)) == Counter(map(tuple, p["stockFindings"])),
                "Incomplete or changed stock npm findings",
            )
        return {
            "originalCounts": counts,
            "reviewedFindings": len(findings),
            "goSupplemental": go_summary,
            "unsupportedOSRetained": row["status"] == "not_completed",
        }

    def finish(self):
        need(self.used == set(self.pending), "Unused or missing reviewed actual scope")
        if self.dossier is not None:
            need(
                self.used_evidence == set(self.evidence),
                "Unused reviewed evidence file",
            )
        for target, original in self.repairs:
            need(
                target in self.observations
                and not any(
                    f["kind"] == "vuln"
                    and f["name"] == original["name"]
                    and f["id"] == original["id"]
                    for f in self.observations[target]
                ),
                "Repaired descendant still reports the original vulnerability",
            )
