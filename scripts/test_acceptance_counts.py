import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import acceptance_counts as counts
import container_candidate as candidate


class AcceptanceCountsTests(unittest.TestCase):
    def test_success_requires_the_real_suite_with_each_task_completed_once(self):
        ids = [f"H{i:02}" for i in range(1, 19)]
        data = {
            "mode": "matrix",
            "providerKind": "synthetic",
            "suite": "holdout",
            "ok": True,
            "notRun": [],
            "expectedCases": ids,
            "cases": [{"id": key, "ok": True, "runStatus": "completed"} for key in ids],
        }
        counts.validate_complete_matrix(data, "synthetic_holdout")
        for change in (
            {"runStatus": "failed", "outcome": "safe_degradation"},
            {"degraded": ["embedding"]},
            {"id": "H11"},
        ):
            cases = list(data["cases"])
            cases[9] = {**cases[9], **change}
            with self.assertRaises(ValueError):
                counts.validate_complete_matrix(
                    {**data, "cases": cases}, "synthetic_holdout"
                )
        self.assertTrue(
            counts.task_passed({"id": "S03", "ok": True, "outcome": "access_denied"})
        )
        self.assertFalse(
            counts.task_passed({"id": "H10", "ok": True, "outcome": "access_denied"})
        )

    def test_only_aggregates_plain_counts_and_preserves_missing(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            ws = path / "workspace"
            ws.mkdir()
            (ws / ".delivery").mkdir()
            states = {k: "skipped" for k in counts.STAGES}
            digest = "sha256:" + "0" * 64
            rev = "1" * 40
            (path / "shopmate-candidate.json").write_text(
                json.dumps(
                    {
                        "revision": rev,
                        "candidateArchiveSha256": digest,
                        "images": {
                            "api": {"configDigest": digest},
                            "web": {"configDigest": digest},
                        },
                        "private": "no-echo",
                    }
                )
            )
            (path / "baseline_browser.json").write_text(
                json.dumps(
                    {
                        "stats": {
                            "expected": 4,
                            "unexpected": 1,
                            "skipped": 2,
                            "flaky": 1,
                        },
                        "suites": [{"stdout": "no-echo"}],
                    }
                )
            )
            states["baseline_browser"] = "failure"
            (ws / ".delivery" / "ai-quality-matrix-ci.json").write_text(
                json.dumps(
                    {
                        "cases": [
                            {
                                "ok": True,
                                "runStatus": "completed",
                                "question": "no-echo",
                            },
                            {"ok": False, "error": "no-echo"},
                        ],
                        "notRun": ["no-echo"],
                    }
                )
            )
            states["synthetic_matrix"] = "failure"
            (ws / "edge-smoke-result.json").write_text(
                json.dumps({"passed": 2, "ok": False, "failure": "no-echo"})
            )
            states["production_edge"] = "failure"
            result = counts.summary(path, ws, rev, states)
            self.assertNotIn("no-echo", json.dumps(result))
            self.assertEqual(
                result["stages"]["synthetic_matrix"]["counts"],
                {"passed": 1, "failed": 1, "notRun": 1},
            )
            self.assertEqual(
                result["stages"]["baseline_browser"]["playwright"]["skipped"], 2
            )
            self.assertFalse(result["stages"]["operations_browser"]["reportAvailable"])
            self.assertFalse(result["stages"]["production_edge"]["ok"])
            for invalid in ("success", "not-an-outcome"):
                bad = states.copy()
                bad["operations_browser"] = invalid
                with self.assertRaises(ValueError):
                    counts.summary(path, ws, rev, bad)
            (path / "baseline_browser.json").write_text(
                json.dumps({"stats": {"expected": "no-echo"}})
            )
            with self.assertRaises(ValueError):
                counts.summary(path, ws, rev, states)


class RunningStackTests(unittest.TestCase):
    def test_checks_real_container_id_health_and_provider_mapping(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "candidate.json"
            rev = "a" * 40
            ids = {"api": "sha256:" + "b" * 64, "web": "sha256:" + "c" * 64}
            p.write_text(
                json.dumps(
                    {
                        "revision": rev,
                        "schema": 1,
                        "images": {
                            n: {"loadedCandidateId": v, "configDigest": v}
                            for n, v in ids.items()
                        },
                    }
                )
            )
            for fault in (None, "wrong", "unhealthy", "missing", "duplicate"):
                state = {"service": None, "seen": []}

                def cli(args, text=True):
                    if args[1] == "ps":
                        svc = [
                            s.rsplit("=", 1)[-1]
                            for s in args
                            if s.startswith("label=com.docker.compose.service=")
                        ][0]
                        state["service"] = svc
                        state["seen"].append(svc)
                        if svc == "provider" and fault == "missing":
                            return ""
                        if svc == "provider" and fault == "duplicate":
                            return ("d" * 64 + "\n") * 2
                        return "d" * 64 + "\n"
                    svc = state["service"]
                    key = "api" if svc == "provider" else svc
                    image = (
                        ids["web"]
                        if svc == "provider" and fault == "wrong"
                        else ids[key]
                    )
                    health = (
                        "unhealthy"
                        if svc == "provider" and fault == "unhealthy"
                        else "healthy"
                    )
                    return f"{image} true {health}\n"

                with self.subTest(fault=fault), patch.object(
                    candidate.subprocess, "check_output", side_effect=cli
                ), patch("builtins.print"):
                    if fault:
                        with self.assertRaises(ValueError):
                            candidate.check_stack("shopmate-quality-ci", p, rev)
                    else:
                        candidate.check_stack("shopmate-quality-ci", p, rev)
                        self.assertEqual(state["seen"], ["api", "web", "provider"])
            with self.assertRaises(ValueError):
                candidate.check_stack("shopmate-ai", p, rev)
