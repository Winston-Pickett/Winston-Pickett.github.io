#!/usr/bin/env python3
"""Record Europe production checkpoints without confusing them with publication.

Private editorial production currently supplies an approved package. Missing
inputs are explicit exceptions; this program never invents a daily edition.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

from checkpoint import file_sha, immutable_json, load_json, timestamp, validate_snapshot, within

PREFIX = Path("european-readiness/production")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_pointer(root, path):
    pointer = load_json(path)
    target = within(root, pointer["snapshot_path"])
    if file_sha(target) != pointer["snapshot_sha256"]:
        raise ValueError("Snapshot pointer checksum mismatch")
    return target, pointer


def snapshot_from_ready(root, edition):
    ready = load_json(root / PREFIX / "ready.json")
    if ready.get("edition_date") != edition:
        raise ValueError(f"Approved package is for {ready.get('edition_date')}; expected {edition}")
    package_path = within(root, ready["package_path"])
    if file_sha(package_path) != ready["package_sha256"]:
        raise ValueError("Ready package checksum mismatch")
    package = load_json(package_path)
    snapshot_path = within(root, package["snapshot"]["path"])
    if file_sha(snapshot_path) != package["snapshot"]["sha256"]:
        raise ValueError("Package snapshot checksum mismatch")
    return snapshot_path, package


def validate_frozen_pointer(root, edition, snapshot_path, snapshot, pointer):
    if not isinstance(pointer, dict) or not isinstance(pointer.get("frozen_at"), str):
        raise ValueError("FROZEN_INPUT_MALFORMED: frozen pointer requires an actual timezone-aware freeze timestamp")
    expected = {"edition_date": edition, "snapshot_path": str(snapshot_path.relative_to(root)),
                "snapshot_sha256": file_sha(snapshot_path), "research_cutoff": snapshot["research_cutoff"],
                "target_cutoff": snapshot["scheduled_cutoff"]}
    if any(pointer.get(key) != value for key, value in expected.items()):
        raise ValueError("FROZEN_INPUT_MISMATCH: existing frozen pointer does not match the approved snapshot")
    frozen_at = timestamp(pointer.get("frozen_at", ""))
    if not max(timestamp(snapshot["created_at"]), timestamp(snapshot["scheduled_cutoff"])) <= frozen_at <= timestamp(now()) + timedelta(minutes=1):
        raise ValueError("FROZEN_INPUT_TIME: freeze must follow snapshot creation and the cutoff, using its actual time")


def freeze_candidate(root, edition, expected_snapshot=None):
    """Freeze one exact candidate; normal and recovery callers share the same gates."""
    candidate = root / PREFIX / "candidates" / f"{edition}.json"
    if not candidate.exists():
        raise ValueError("RESEARCH_HANDOFF_MISSING: no timestamped European candidate snapshot was submitted")
    snapshot_path, pointer = read_pointer(root, candidate)
    snapshot = load_json(snapshot_path)
    if pointer.get("edition_date") != edition or snapshot.get("edition_date") != edition:
        raise ValueError("Candidate pointer or snapshot has the wrong edition date")
    if expected_snapshot is not None and (snapshot_path != expected_snapshot or file_sha(snapshot_path) != file_sha(expected_snapshot)):
        raise ValueError("CANDIDATE_MISMATCH: candidate differs from the approved package; do not replace its frozen input")
    validation = validate_snapshot(snapshot, root)
    if not validation["integrity_passed"]:
        raise ValueError("SNAPSHOT_INTEGRITY: " + "; ".join(validation["errors"]))
    if snapshot.get("kind") != "scheduled":
        raise ValueError("A morning cutoff cannot disguise a recovery/correction as an ordinary scheduled snapshot")
    frozen = root / PREFIX / "frozen" / f"{edition}.json"
    if frozen.exists():
        value = load_json(frozen)
        validate_frozen_pointer(root, edition, snapshot_path, snapshot, value)
        return value
    value = {"edition_date": edition, "snapshot_path": str(snapshot_path.relative_to(root)),
             "snapshot_sha256": file_sha(snapshot_path), "research_cutoff": snapshot["research_cutoff"],
             "target_cutoff": snapshot["scheduled_cutoff"], "frozen_at": now()}
    validate_frozen_pointer(root, edition, snapshot_path, snapshot, value)
    # Exclusive creation protects an existing pointer even if another writer races this check.
    immutable_json(frozen, value)
    return value


def recover_missing_freeze(root, edition, phase, snapshot_path, snapshot):
    """Resume only the missing freeze stage, without re-running research or changing bytes."""
    frozen = root / PREFIX / "frozen" / f"{edition}.json"
    if frozen.exists():
        validate_frozen_pointer(root, edition, snapshot_path, snapshot, load_json(frozen))
        return None
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    if not re.fullmatch(r"[A-Za-z0-9]+", run) or not re.fullmatch(r"[0-9]+", attempt):
        raise ValueError("Invalid run identifier")
    value = freeze_candidate(root, edition, expected_snapshot=snapshot_path)
    candidate = root / PREFIX / "candidates" / f"{edition}.json"
    receipt = {"schema_version": 1, "edition_date": edition, "phase": "freeze", "trigger_phase": phase,
               "status": "passed", "recovered": True, "recorded_at": value["frozen_at"],
               "publication_verified": False, "snapshot_sha256": value["snapshot_sha256"],
               "candidate_sha256": file_sha(candidate), "frozen_pointer_sha256": file_sha(frozen),
               "finding": "Recovered the missing morning freeze from the exact approved candidate. Actual freeze time recorded; prior failed attempts and research cutoff preserved.",
               "errors": []}
    history = root / PREFIX / "cycles" / edition / f"{run}-{attempt}-{phase}-freeze-recovery.json"
    immutable_json(history, receipt)
    return {"receipt_path": str(history.relative_to(root)), "receipt_sha256": file_sha(history),
            "frozen_at": value["frozen_at"], "snapshot_sha256": value["snapshot_sha256"]}


def checkpoint(root: Path, edition: str, phase: str) -> dict:
    result = {"schema_version": 1, "edition_date": edition, "phase": phase,
              "recorded_at": now(), "publication_verified": False,
              "status": "blocked", "errors": []}
    try:
        if phase == "freeze":
            value = freeze_candidate(root, edition)
            result.update(status="passed", snapshot_sha256=value["snapshot_sha256"],
                          finding="Research snapshot is immutable; publication has not yet been evaluated.")
        else:
            snapshot_path, package = snapshot_from_ready(root, edition)
            snapshot = load_json(snapshot_path)
            if snapshot.get("kind") == "scheduled":
                recovery = recover_missing_freeze(root, edition, phase, snapshot_path, snapshot)
                if recovery is not None:
                    result["freeze_recovery"] = recovery
            command = [sys.executable, str(root / "scripts/europe_readiness/publish.py"), "validate",
                       "--root", str(root), "--ready", str(root / PREFIX / "ready.json"),
                       "--expected-date", edition]
            completed = subprocess.run(command, text=True, capture_output=True, timeout=240)
            if completed.returncode:
                raise ValueError("PACKAGE_INTEGRITY: " + (completed.stdout or completed.stderr)[-4000:])
            result.update(status="passed", snapshot_sha256=file_sha(snapshot_path),
                          finding=("Reused the exact approved Word-derived package supplied by the authenticated editorial worker. "
                                   "No private Word generation inside GitHub was claimed." if phase == "build" else
                                   "Public package integrity and prior mandatory QA evidence validated. Live publication remains unverified."))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        result["errors"] = [str(error)]
    return result


def save_result(root, result, output):
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    if not re.fullmatch(r"[A-Za-z0-9]+", run) or not re.fullmatch(r"[0-9]+", attempt):
        raise ValueError("Invalid run identifier")
    history = root / PREFIX / "cycles" / result["edition_date"] / f"{run}-{attempt}-{result['phase']}.json"
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    history.parent.mkdir(parents=True, exist_ok=True)
    if history.exists() and history.read_text() != payload:
        raise ValueError("Attempt receipt already exists; do not overwrite history")
    history.write_text(payload, encoding="utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(payload, encoding="utf-8")
    return history


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--edition", default=datetime.now(ZoneInfo("America/New_York")).date().isoformat())
    parser.add_argument("--phase", choices=("freeze", "build", "qa"), required=True)
    parser.add_argument("--output", type=Path, default=Path("europe-checkpoint.json"))
    args = parser.parse_args(argv)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.edition):
        parser.error("Edition must use YYYY-MM-DD")
    datetime.strptime(args.edition, "%Y-%m-%d")
    root = args.root.resolve()
    result = checkpoint(root, args.edition, args.phase)
    save_result(root, result, args.output)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
