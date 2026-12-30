"""Separate the build receipt from the caller's local coordination lock."""

import json
import os
from pathlib import Path
import re


def require_local_slot():
    path = os.environ.get("SHOPMATE_COORDINATION_LOCK")
    holder = os.environ.get("SHOPMATE_COORDINATION_HOLDER", "")
    nonce = os.environ.get("DOT7_HEAVY_NONCE", "")
    if (
        not path
        or not holder.endswith("ShopMate-AI")
        or not re.fullmatch("[0-9a-f]{32}", nonce)
    ):
        raise RuntimeError("No project-specific build coordinator")
    state = json.loads(Path(path).read_text("utf-8-sig"))
    if state.get("holder") != holder or state.get("nonce") != nonce:
        raise RuntimeError("The local lock is not held by this project")
    if not isinstance(state.get("pid"), int) or state["pid"] <= 0:
        raise RuntimeError("No actual owner process identity")
    return state


def validate_hosted_build(revision):
    # A hosted job has its own worker and does not contend for the user's shared engine.
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("GITHUB_SHA") != revision
    ):
        raise RuntimeError("Hosted checkout cannot replace local coordination")
