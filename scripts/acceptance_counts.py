"""Retain stage outcomes, counts and candidate identity, never prompts, payloads or traces."""

import argparse
import json
import os
import re
from pathlib import Path

BROWSER = (
    "baseline_browser",
    "https_browser",
    "auth_browser",
    "operations_browser",
    "maintenance_browser",
    "quality_browser",
)
AI = {
    "synthetic_matrix": "ai-quality-matrix-ci.json",
    "synthetic_holdout": "ai-quality-holdout-ci.json",
}
STAGES = (*BROWSER, "production_edge", *AI, "corresponding_sources")
OUTCOMES = {"success", "failure", "skipped", "cancelled", "not-reported"}


def task_passed(row):
    if row.get("id") == "S03":
        return (
            row["ok"]
            and row.get("outcome") == "access_denied"
            and not row.get("runStatus")
        )
    return row["ok"] and row.get("runStatus") == "completed" and not row.get("degraded")


def validate_complete_matrix(data, stage):
    holdout = stage == "synthetic_holdout"
    groups = {"H": 18} if holdout else {"K": 12, "F": 8, "C": 6, "S": 6, "A": 8}
    expected = sorted(
        f"{prefix}{i:02}" for prefix, n in groups.items() for i in range(1, n + 1)
    )
    if (
        data.get("providerKind") != "synthetic"
        or data.get("mode") != "matrix"
        or data.get("suite") != ("holdout" if holdout else "contract")
        or data.get("ok") is not True
        or data.get("fatal")
        or data["notRun"]
        or sorted(data.get("expectedCases", [])) != expected
        or sorted(row.get("id", "") for row in data["cases"]) != expected
        or not all(task_passed(row) for row in data["cases"])
    ):
        raise ValueError("Incomplete or degraded synthetic AI stage")


def count(value):
    if type(value) is not int or value < 0:
        raise ValueError("Unexpected acceptance count")
    return value


def summary(reports, workspace, revision, outcomes):
    if (
        not re.fullmatch(r"[a-f0-9]{40}", revision)
        or set(outcomes) != set(STAGES)
        or not all(v in OUTCOMES for v in outcomes.values())
    ):
        raise ValueError("Invalid acceptance metadata")
    result = {
        "revision": revision,
        "provider": "synthetic",
        "stages": {k: {"outcome": v} for k, v in outcomes.items()},
    }
    record = reports / "shopmate-candidate.json"
    if record.exists():
        candidate = json.loads(record.read_bytes())
        if candidate["revision"] != revision or set(candidate["images"]) != {
            "api",
            "web",
        }:
            raise ValueError("Unexpected candidate metadata")
        identities = {
            "runtimeArchive": candidate["candidateArchiveSha256"],
            **{
                name: entry["configDigest"]
                for name, entry in candidate["images"].items()
            },
        }
        if not all(
            re.fullmatch(r"sha256:[0-9a-f]{64}", d) for d in identities.values()
        ):
            raise ValueError("Unexpected candidate digest")
        result["candidate"] = identities
    for key in BROWSER:
        stage = result["stages"][key]
        path = reports / (key + ".json")
        stage["scope"] = "source" if key in BROWSER[:2] else "candidate-container"
        stage["reportAvailable"] = path.is_file()
        if path.is_file():
            stats = json.loads(path.read_bytes())["stats"]
            stage["playwright"] = {
                k: count(stats[k])
                for k in ("expected", "unexpected", "flaky", "skipped")
            }
        elif stage["outcome"] == "success":
            raise ValueError("A successful browser stage lacks its numeric report")
    for key, name in AI.items():
        stage = result["stages"][key]
        path = workspace / ".delivery" / name
        stage["reportAvailable"] = path.is_file()
        if path.is_file():
            data = json.loads(path.read_bytes())
            cases = data["cases"]
            not_run = data["notRun"]
            if (
                not isinstance(cases, list)
                or not isinstance(not_run, list)
                or not all(type(i.get("ok")) is bool for i in cases)
            ):
                raise ValueError("Unexpected synthetic AI result format")
            if stage["outcome"] == "success":
                validate_complete_matrix(data, key)
            passed = sum(task_passed(x) for x in cases)
            stage["counts"] = {
                "passed": passed,
                "failed": len(cases) - passed,
                "notRun": len(not_run),
            }
        elif stage["outcome"] == "success":
            raise ValueError("A successful AI stage lacks its numeric report")
    edge = workspace / "edge-smoke-result.json"
    stage = result["stages"]["production_edge"]
    stage["reportAvailable"] = edge.is_file()
    if edge.is_file():
        data = json.loads(edge.read_bytes())
        if type(data.get("ok")) is not bool:
            raise ValueError("Unexpected isolated TLS result")
        stage["completedChecks"] = count(data["passed"])
        stage["ok"] = data["ok"]
    elif stage["outcome"] == "success":
        raise ValueError("Successful edge stage lacks its report")
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reports", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--revision", required=True)
    args = p.parse_args()
    outcomes = {
        k: os.environ.get("STEP_" + k.upper()) or "not-reported" for k in STAGES
    }
    args.output.write_text(
        json.dumps(summary(args.reports, Path.cwd(), args.revision, outcomes), indent=2)
        + "\n"
    )
