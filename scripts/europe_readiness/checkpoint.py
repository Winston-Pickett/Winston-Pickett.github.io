#!/usr/bin/env python3
"""Europe Readiness immutable inputs, arithmetic and release gates.

This module validates evidence *contracts*, not the truth of a news report.
Editorial judgments and readable-size visual inspection must be supplied by an
identified reviewer. A successful freeze is deliberately not release approval.
Only Python's standard library is required.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import urlparse
from xml.etree import ElementTree
import zipfile
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
REGISTERS = ("Incident", "Readiness", "Strategic")
ADDITIVE = {"dated", "overlap"}
CAUSES = ("H1", "H2", "D1", "D2")
SEVERITIES = ("S5", "S4", "S3", "S2", "S1", "NR")
SECTORS = (
    "Energy, electricity & fuel", "Water & wastewater", "Nuclear facilities & safety",
    "Telecommunications", "Information technology & data", "Banking & financial services",
    "Aviation & airspace", "Maritime, shipping & ports", "Rail, road & logistics",
    "Healthcare & public health", "Manufacturing & industrial", "Food & agriculture",
    "Chemical & hazardous materials", "Commercial facilities & retail",
    "Government & public services", "Emergency services & civil protection",
    "Defence & military", "Multi-sector / undetermined",
)
MECHANISMS = (
    "Military or kinetic action", "Physical sabotage", "Terrorism and deliberate violence",
    "Cyberattack", "Malicious operational technology interference", "Espionage and hybrid activity",
    "Electronic interference", "Equipment or mechanical failure", "Software or technical failure",
    "Human or contractor error", "Severe weather and natural hazards", "Financial distress",
    "Workforce or capacity constraints", "Supply-chain interruption", "Unresolved cause",
)
REQUIRED_CHECKS = (
    "editorial_evidence", "record_reconciliation", "mandatory_content", "word_pdf_parity",
    "full_page_visual", "map_certification", "links_navigation", "file_integrity", "derivative_parity",
)
REQUIRED_ARTIFACTS = ("master_docx", "pdf", "abbreviated_docx")
STAGES = ("frozen", "built", "qa_passed", "committed", "public_verified")
CRITICAL_KINDS = {
    "pdf_corruption", "counts", "unsupported_material_claim", "missing_register", "parity",
    "map_integrity", "material_visual", "integrity",
}
NONCRITICAL_KINDS = {"late_incident", "optional_source", "minor_visual", "supplementary_research"}
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    # Reject duplicate JSON keys; a parser-dependent input is not a valid snapshot.
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    text = gzip.decompress(path.read_bytes()).decode("utf-8") if path.suffix == ".gz" else path.read_text(encoding="utf-8")
    return json.loads(text, object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON number: {value}")))


def timestamp(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamp must include UTC offset")
    return dt


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def within(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("File reference must be a nonempty relative path")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"File reference escapes its input root: {relative}")
    return path


def reference(path: Path, root: Path) -> dict:
    path = path.resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Input outside root: {path.name}; copy it into the versioned input directory first")
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Missing or empty input: {path}")
    return {"path": path.relative_to(root.resolve()).as_posix(), "sha256": file_sha(path), "bytes": path.stat().st_size}


def check_reference(ref: dict, root: Path, label: str, errors: list[str]) -> Path | None:
    try:
        if not isinstance(ref, dict) or not HEX64.fullmatch(str(ref.get("sha256", ""))):
            raise ValueError("Missing SHA-256")
        path = within(root, ref.get("path"))
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError("Missing or empty file")
        if "bytes" in ref and path.stat().st_size != ref["bytes"]:
            raise ValueError("Byte count mismatch")
        if file_sha(path) != ref["sha256"]:
            raise ValueError("SHA-256 mismatch")
        return path
    except (ValueError, OSError, TypeError) as exc:
        errors.append(f"{label}: {exc}")
        return None


def immutable_json(path: Path, value: Any) -> None:
    """An immutable checkpoint can be retried identically, never overwritten."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError:
        if path.read_text(encoding="utf-8") != payload:
            raise ValueError(f"Immutable checkpoint already exists: {path}; use a new revision")


def code(value: Any) -> str:
    return str(value or "").split(" ", 1)[0]


def valid_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    u = urlparse(value)
    return u.scheme in {"http", "https"} and bool(u.hostname) and not u.username


def record_sources(record: dict) -> list[str]:
    values = list(record.get("release_sources") or [])
    values += [entry[1] for entry in record.get("urls", []) if isinstance(entry, list) and len(entry) == 2]
    return sorted({url for url in values if valid_url(url)})


def population(record: dict) -> str:
    return record.get("primary_register", "") if record.get("eligibility") in ADDITIVE else "Nonadditive"


def records_by_id(data: dict, errors: list[str], label: str) -> dict[str, dict]:
    records = data.get("records")
    if not isinstance(records, list) or not records:
        errors.append(f"{label}: mandatory cumulative records are absent or empty")
        return {}
    result = {}
    for record in records:
        rid = record.get("id") if isinstance(record, dict) else None
        if not isinstance(rid, str) or not rid.strip():
            errors.append(f"{label}: record without a stable ID")
        elif rid in result:
            errors.append(f"{label}: duplicate stable ID {rid}")
        else:
            result[rid] = record
    return result


def analyse_register(data: dict, previous: dict | None = None) -> dict:
    errors: list[str] = []
    records = records_by_id(data, errors, "register")
    edition = date.fromisoformat(data.get("edition", data.get("edition_date", "")))
    start = edition - timedelta(days=59)
    if data.get("window_start") != start.isoformat():
        errors.append("window_start is not edition date minus 59 calendar dates")
    try:
        cutoff = timestamp(data.get("cutoff", ""))
        if cutoff.astimezone(NY).date() != edition:
            errors.append("Research cutoff does not fall on the edition date in America/New_York")
    except (ValueError, TypeError, AttributeError):
        errors.append("Research cutoff is missing or does not include a valid timezone offset")
        cutoff = None
    counts = Counter({name: 0 for name in REGISTERS})
    eligibilities = Counter()
    mechanism_cells = Counter()
    sector_cells = Counter()
    dated_incident_ids, overlap_ids = [], []
    for rid, record in records.items():
        eligible = record.get("eligibility") in ADDITIVE
        eligibilities[record.get("eligibility", "missing")] += 1
        weight = record.get("count_contribution")
        if type(weight) is not int or weight != int(eligible):
            errors.append(f"{rid}: count_contribution contradicts eligibility")
        if record.get("primary_register") not in REGISTERS:
            errors.append(f"{rid}: invalid primary register")
        if not eligible:
            if not record.get("release_reason"):
                errors.append(f"{rid}: nonadditive disposition lacks a reason")
            continue
        counts[record.get("primary_register", "invalid")] += 1
        if record.get("release_disposition") != "included":
            errors.append(f"{rid}: additive record is not dispositioned included")
        if record.get("sector") not in SECTORS:
            errors.append(f"{rid}: primary sector is outside the frozen 18-sector taxonomy")
        if not record_sources(record):
            errors.append(f"{rid}: no valid retained evidence URL")
        if not record.get("event_date_basis") or not record.get("release_finding"):
            errors.append(f"{rid}: missing dated evidence basis or supported finding")
        if record.get("eligibility") == "dated":
            try:
                onset = date.fromisoformat(record.get("date", ""))
                if not start <= onset <= edition:
                    errors.append(f"{rid}: dated event outside the 60-calendar-date window")
            except (ValueError, TypeError):
                errors.append(f"{rid}: dated eligibility has no precise event date")
        else:
            overlap_ids.append(rid)
            if not record.get("overlap_basis"):
                errors.append(f"{rid}: overlap has no documented in-window effect basis")
        if record.get("primary_register") == "Incident":
            cause, severity = code(record.get("cause_class")), code(record.get("severity"))
            if record.get("mechanism") not in MECHANISMS or cause not in CAUSES or severity not in SEVERITIES:
                errors.append(f"{rid}: invalid incident mechanism, cause class or severity")
            else:
                mechanism_cells[record["mechanism"], cause] += 1
                sector_cells[record["sector"], severity] += 1
            if not record.get("severity_rationale"):
                errors.append(f"{rid}: severity (including NR) lacks a rationale")
            if record.get("eligibility") == "dated":
                dated_incident_ids.append(rid)
        elif any(code(record.get(key)) != "NA" for key in ("cause_class", "severity", "mechanism")):
            errors.append(f"{rid}: nonincident carries an incident cause/mechanism/severity value")
    computed_counts = {name: counts[name] for name in REGISTERS}
    total = sum(computed_counts.values())
    if data.get("counts") != computed_counts:
        errors.append("Declared register counts do not reconcile to unique eligible IDs")
    if data.get("identity_count") != len(records):
        errors.append("Declared identity_count does not reconcile to preserved IDs")
    if "eligibility_counts" in data and data["eligibility_counts"] != dict(eligibilities):
        errors.append("Declared eligibility_counts do not reconcile")
    if "release_disposition_summary" in data:
        summary = data["release_disposition_summary"]
        if summary.get("included") != total or summary.get("nonadditive") != len(records) - total:
            errors.append("Declared release_disposition_summary is stale or unreconciled")
    if sum(mechanism_cells.values()) != counts["Incident"] or sum(sector_cells.values()) != counts["Incident"]:
        errors.append("Incident-only matrices do not reconcile to the incident population")
    prefix = edition.strftime("%b").lower() + str(edition.day)
    for suffix, cells in (("mechanism_counts", mechanism_cells), ("sector_counts", sector_cells)):
        if f"{prefix}_{suffix}" in data:
            claimed = data[f"{prefix}_{suffix}"]
            actual = sorted([[a, b, n] for (a, b), n in cells.items()])
            if sorted(claimed) != actual:
                errors.append(f"Declared {prefix}_{suffix} does not match regenerated cells")
    bridge = None
    if previous is not None:
        prior = records_by_id(previous, errors, "previous register")
        missing = sorted(set(prior) - set(records))
        if missing:
            errors.append("Historical IDs were deleted: " + ", ".join(missing))
        transitions = []
        for rid in sorted(records):
            old, new = population(prior[rid]) if rid in prior else "New identity", population(records[rid])
            if old != new:
                reason = records[rid].get("release_reason") or records[rid].get("classification_basis")
                if not reason:
                    errors.append(f"{rid}: population change has no audit reason")
                transitions.append({"id": rid, "from": old, "to": new, "reason": reason})
        previous_counts = {name: sum(population(r) == name for r in prior.values()) for name in REGISTERS}
        movement = {}
        for name in REGISTERS:
            additions = sorted(t["id"] for t in transitions if t["to"] == name)
            exclusions = sorted(t["id"] for t in transitions if t["from"] == name)
            if previous_counts[name] + len(additions) - len(exclusions) != counts[name]:
                errors.append(f"{name}: ID-level reconciliation bridge does not balance")
            movement[name] = {"previous": previous_counts[name], "additions": additions,
                              "exclusions": exclusions, "current": counts[name]}
        bridge = {"previous_edition": previous.get("edition"), "previous_identities": len(prior),
                  "new_ids": sorted(set(records) - set(prior)), "missing_ids": missing,
                  "retained_previous_ids": len(set(prior) & set(records)),
                  "current_identities": len(records), "populations": movement, "transitions": transitions}
    return {"edition": edition.isoformat(), "window_start": start.isoformat(), "window_end": edition.isoformat(),
            "identity_count": len(records), "counts": computed_counts, "nonadditive": len(records) - total,
            "eligibility_counts": dict(sorted(eligibilities.items())),
            "mechanism_matrix": {row: {column: mechanism_cells[row, column] for column in CAUSES} for row in MECHANISMS},
            "severity_matrix": {row: {column: sector_cells[row, column] for column in SEVERITIES} for row in SECTORS},
            "dated_incident_ids": sorted(dated_incident_ids), "overlap_ids": sorted(overlap_ids),
            "bridge": bridge, "errors": errors, "integrity_passed": not errors,
            "notice": "Arithmetic and structure only; editorial evidence and document certification remain separate."}


def collection_decision(coverage: dict, exceptions: list[dict]) -> tuple[str, list[str]]:
    errors = []
    status = coverage.get("status")
    if status not in {"complete", "limited"}:
        errors.append("Coverage must explicitly be complete or limited")
    disclosures = coverage.get("disclosures", [])
    if status == "limited" and (not isinstance(disclosures, list) or not disclosures):
        errors.append("Limited collection requires exact disclosed assessment gaps")
    for disclosure in disclosures:
        if not isinstance(disclosure, dict) or any(not disclosure.get(k) for k in ("scope", "what_was_not_assessed", "reason")):
            errors.append("Coverage disclosure lacks scope, what was not assessed, or reason")
    if not isinstance(exceptions, list):
        return "blocked", errors + ["Exception queue must be an array"]
    ids = set()
    for item in exceptions:
        if not isinstance(item, dict) or not item.get("id") or item["id"] in ids:
            errors.append("Exception queue contains a missing or duplicate ID")
            continue
        ids.add(item["id"])
        if item.get("status") == "resolved":
            if not item.get("resolution") or not item.get("reviewer") or not item.get("evidence"):
                errors.append(f"Exception {item['id']}: resolved without reviewed evidence")
            continue
        if item.get("status") not in {"open", "deferred"}:
            errors.append(f"Exception {item['id']}: invalid status")
        if item.get("kind") in CRITICAL_KINDS or item.get("materiality") != "not_material":
            errors.append(f"Exception {item['id']}: unresolved critical/material/unassessed release condition")
        elif item.get("kind") not in NONCRITICAL_KINDS:
            errors.append(f"Exception {item['id']}: unrecognized exception kind requires editorial disposition")
        if not item.get("assessment") or not item.get("reviewer"):
            errors.append(f"Exception {item['id']}: no documented materiality triage")
        if not item.get("disclosure") or not item.get("next_action"):
            errors.append(f"Exception {item['id']}: omission or follow-up is not disclosed")
        if item.get("kind") in {"late_incident", "optional_source", "supplementary_research"}:
            status = "limited"
    if status == "limited" and not disclosures:
        errors.append("Unassessed research requires a limited-collection disclosure in the issue")
    return ("blocked" if errors else "limited-collection" if status == "limited" else "normal"), errors


def make_snapshot(root: Path, paths: dict[str, Path], edition: str, kind: str,
                  recovery_note: str = "", created_at: str | None = None) -> dict:
    refs = {name: reference(path, root) for name, path in paths.items()}
    for name in ("register", "previous_register", "editorial", "coverage", "exceptions"):
        if name not in refs:
            raise ValueError(f"Mandatory frozen input missing: {name}")
    data, previous = load_json(paths["register"]), load_json(paths["previous_register"])
    analysis = analyse_register(data, previous)
    if analysis["errors"]:
        raise ValueError("; ".join(analysis["errors"]))
    if analysis["edition"] != edition:
        raise ValueError("Requested edition and register date differ")
    saved_at = timestamp(created_at or iso_now())
    cutoff = timestamp(data["cutoff"])
    target = datetime.combine(date.fromisoformat(edition), time(7, 15), NY)
    if cutoff > saved_at:
        raise ValueError("The actual research cutoff cannot be in the future")
    if kind == "scheduled":
        if cutoff > target or saved_at.astimezone(NY).date() != date.fromisoformat(edition):
            raise ValueError("Scheduled snapshot misses the 07:15 Eastern cutoff; preserve it as a labeled recovery/correction")
        old_ids = {r["id"] for r in previous["records"]}
        for record in data["records"]:
            if record["id"] not in old_ids:
                try:
                    if timestamp(record["accepted_at"]) > cutoff:
                        raise ValueError(f"{record['id']}: accepted after cutoff; place in the next-edition exception queue")
                except (KeyError, TypeError, AttributeError):
                    raise ValueError(f"{record['id']}: a new scheduled record requires its actual accepted_at timestamp")
    elif kind not in {"recovery", "correction"} or not recovery_note.strip():
        raise ValueError("Recovery/correction snapshots require an explicit truthful timing disclosure")
    coverage, exceptions = load_json(paths["coverage"]), load_json(paths["exceptions"])
    mode, exceptions_errors = collection_decision(coverage, exceptions)
    # Preserve blocked editorial snapshots for recovery. The release gate will refuse them.
    snapshot = {"schema_version": 1, "publication": "Europe Readiness Daily", "region": "Europe",
                "edition_date": edition, "kind": kind, "created_at": saved_at.isoformat(),
                "research_cutoff": cutoff.isoformat(), "scheduled_cutoff": target.isoformat(),
                "recovery_disclosure": recovery_note, "dataset_sha256": refs["register"]["sha256"],
                "files": refs, "analysis": analysis, "collection_mode": mode,
                "editorial_exceptions": exceptions_errors, "release_status": "not_evaluated"}
    snapshot["snapshot_content_sha256"] = digest(snapshot)
    return snapshot


def validate_snapshot(snapshot: dict, root: Path) -> dict:
    errors = []
    body = {k: v for k, v in snapshot.items() if k != "snapshot_content_sha256"}
    if digest(body) != snapshot.get("snapshot_content_sha256"):
        errors.append("Snapshot content hash mismatch")
    if snapshot.get("schema_version") != 1 or snapshot.get("region") != "Europe" or snapshot.get("publication") != "Europe Readiness Daily":
        errors.append("Wrong snapshot schema or regional publication")
    files = snapshot.get("files", {})
    checked = {name: check_reference(ref, root, name, errors) for name, ref in files.items()}
    for name in ("register", "previous_register", "editorial", "coverage", "exceptions"):
        if not checked.get(name):
            errors.append(f"Mandatory frozen input unavailable: {name}")
    if checked.get("register") and checked.get("previous_register"):
        try:
            analysis = analyse_register(load_json(checked["register"]), load_json(checked["previous_register"]))
            errors.extend(analysis["errors"])
            if analysis != snapshot.get("analysis"):
                errors.append("Frozen calculations or ID bridge differ from the exact register bytes")
            if snapshot.get("dataset_sha256") != files["register"]["sha256"]:
                errors.append("Dataset binding differs from frozen register hash")
            if analysis["edition"] != snapshot.get("edition_date"):
                errors.append("Snapshot edition differs from register")
            if timestamp(load_json(checked["register"])["cutoff"]) != timestamp(snapshot.get("research_cutoff", "")):
                errors.append("Snapshot cutoff differs from register")
            if snapshot.get("kind") == "scheduled":
                current, prior = load_json(checked["register"]), load_json(checked["previous_register"])
                old_ids = {r["id"] for r in prior["records"]}
                for record in current["records"]:
                    if record["id"] not in old_ids:
                        if timestamp(record["accepted_at"]) > timestamp(snapshot["research_cutoff"]):
                            errors.append(f"{record['id']}: accepted after editorial cutoff")
        except (ValueError, TypeError, KeyError) as exc:
            errors.append(f"Frozen register validation failed: {exc}")
    mode = "blocked"
    if checked.get("coverage") and checked.get("exceptions"):
        mode, exception_errors = collection_decision(load_json(checked["coverage"]), load_json(checked["exceptions"]))
        if mode != snapshot.get("collection_mode") or exception_errors != snapshot.get("editorial_exceptions"):
            errors.append("Frozen exception/coverage decision differs from its inputs")
    try:
        cutoff, created = timestamp(snapshot["research_cutoff"]), timestamp(snapshot["created_at"])
        target = datetime.combine(date.fromisoformat(snapshot["edition_date"]), time(7, 15), NY)
        if timestamp(snapshot["scheduled_cutoff"]) != target or cutoff > created:
            errors.append("Invalid scheduled or actual cutoff metadata")
        if snapshot.get("kind") == "scheduled":
            if cutoff > target or created.astimezone(NY).date() != target.date():
                errors.append("Scheduled snapshot claims a late or different-date cutoff")
        elif snapshot.get("kind") not in {"recovery", "correction"} or not snapshot.get("recovery_disclosure"):
            errors.append("Recovery/correction lacks an accurate timing disclosure")
    except (KeyError, TypeError, ValueError):
        errors.append("Malformed snapshot timing metadata")
    return {"integrity_passed": not errors, "errors": errors, "collection_mode": mode,
            "release_status": "not_evaluated"}


def inspect_artifacts(paths: dict[str, Path | None], errors: list[str]) -> dict:
    """Independent container/PDF parsing supplements, never replaces, visual review."""
    observations = {}
    for role in ("master_docx", "abbreviated_docx"):
        path = paths.get(role)
        if not path:
            continue
        try:
            with zipfile.ZipFile(path) as archive:
                if sum(item.file_size for item in archive.infolist()) > 256 * 1024 * 1024:
                    raise ValueError("DOCX expanded size exceeds the document limit")
                if archive.testzip() is not None:
                    raise ValueError("DOCX CRC validation failed")
                if "[Content_Types].xml" not in archive.namelist():
                    raise ValueError("Missing DOCX content types")
                tree = ElementTree.fromstring(archive.read("word/document.xml"))
                text = "".join(tree.itertext()).strip()
                if not text:
                    raise ValueError("Word document has no content")
                observations[role] = {"zip_integrity": "passed", "document_xml": "parsed"}
        except (OSError, ValueError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            errors.append(f"{role}: invalid DOCX container: {exc}")
    try:
        import fitz
    except ImportError:
        errors.append("PDF parser unavailable; install the pinned PyMuPDF production dependency")
        return observations
    for role in ("pdf", "abbreviated_pdf"):
        path = paths.get(role)
        if not path:
            continue
        try:
            if not path.read_bytes().startswith(b"%PDF-"):
                raise ValueError("PDF magic bytes are absent")
            with fitz.open(path) as document:
                if document.needs_pass or document.page_count < 1:
                    raise ValueError("Encrypted or empty PDF")
                if document.is_repaired:
                    raise ValueError("PDF required parser repair")
                for number, page in enumerate(document, 1):
                    if not page.get_text().strip():
                        raise ValueError(f"No selectable text on page {number}")
                observations[role] = {"page_count": document.page_count, "parse": "passed"}
        except Exception as exc:
            # PyMuPDF's parse exception type differs across its supported versions.
            errors.append(f"{role}: PDF integrity failure: {exc}")
    return observations


def release_gate(snapshot_path: Path, root: Path, qa_path: Path, artifact_root: Path) -> dict:
    snapshot = load_json(snapshot_path)
    validation = validate_snapshot(snapshot, root)
    errors = list(validation["errors"])
    coverage = load_json(within(root, snapshot["files"]["coverage"]["path"]))
    exceptions = load_json(within(root, snapshot["files"]["exceptions"]["path"]))
    mode, collection_errors = collection_decision(coverage, exceptions)
    errors.extend(collection_errors)
    qa = load_json(qa_path)
    snapshot_sha = file_sha(snapshot_path)
    if qa.get("snapshot_sha256") != snapshot_sha or qa.get("dataset_sha256") != snapshot["dataset_sha256"]:
        errors.append("QA attestation is not bound to this exact snapshot and register")
    artifacts = qa.get("artifacts", {})
    paths = {name: check_reference(ref, artifact_root, f"artifact {name}", errors) for name, ref in artifacts.items()}
    for role in REQUIRED_ARTIFACTS:
        if not paths.get(role):
            errors.append(f"Mandatory artifact missing: {role}")
    artifact_observations = inspect_artifacts(paths, errors)
    artifact_hashes = {name: ref.get("sha256") for name, ref in artifacts.items()}
    checks = qa.get("checks", {})
    for name in REQUIRED_CHECKS:
        item = checks.get(name, {})
        if not isinstance(item, dict) or item.get("status") != "passed":
            errors.append(f"Mandatory QA check not passed: {name}")
            continue
        if not item.get("reviewer") or not item.get("finding"):
            errors.append(f"{name}: reviewer and substantive finding are required")
        try:
            reviewed_at = timestamp(item.get("completed_at", ""))
            if reviewed_at < timestamp(snapshot["created_at"]):
                errors.append(f"{name}: review predates this frozen snapshot")
            if reviewed_at > datetime.now(timezone.utc) + timedelta(minutes=1):
                errors.append(f"{name}: review timestamp is in the future")
        except (TypeError, ValueError, AttributeError):
            errors.append(f"{name}: review timestamp is missing or invalid")
        if item.get("dataset_sha256") != snapshot["dataset_sha256"] or item.get("artifact_sha256") != artifact_hashes:
            errors.append(f"{name}: review does not bind the current artifact bytes and dataset")
        check_reference(item.get("evidence"), artifact_root, f"{name} evidence", errors)
    visual = checks.get("full_page_visual", {})
    if not isinstance(visual, dict):
        visual = {}
    for prefix in ("pdf", "abbreviated"):
        count, pages = visual.get(f"{prefix}_page_count"), visual.get(f"{prefix}_pages_inspected")
        if type(count) is not int or count < 1 or not isinstance(pages, list) or pages != list(range(1, count + 1)):
            errors.append(f"Readable-size visual inspection is incomplete: {prefix}")
        observed = artifact_observations.get("pdf" if prefix == "pdf" else "abbreviated_pdf", {}).get("page_count")
        if observed is not None and count != observed:
            errors.append(f"Visual review page count does not match parsed artifact: {prefix}")
    result = {"schema_version": 1, "edition_date": snapshot.get("edition_date"), "checked_at": iso_now(),
              "snapshot_sha256": snapshot_sha, "dataset_sha256": snapshot["dataset_sha256"],
              "qa_sha256": file_sha(qa_path), "artifact_sha256": artifact_hashes,
              "artifact_observations": artifact_observations,
              "release_mode": "blocked" if errors else mode, "release_approved": not errors,
              "errors": errors, "collection_disclosures": coverage.get("disclosures", []),
              "public_verification": "not_performed"}
    return result


def record_stage(state_dir: Path, snapshot_path: Path, stage: str, status: str,
                 evidence_path: Path, artifact_hashes: dict[str, str]) -> dict:
    if stage not in STAGES or status not in {"passed", "failed"}:
        raise ValueError("Unknown stage or status")
    if not all(HEX64.fullmatch(str(v)) for v in artifact_hashes.values()):
        raise ValueError("Every artifact binding must be a SHA-256 digest")
    snapshot_sha = file_sha(snapshot_path)
    snapshot = load_json(snapshot_path)
    evidence = load_json(evidence_path)
    if evidence.get("snapshot_sha256") != snapshot_sha:
        raise ValueError("Stage evidence does not bind this snapshot")
    entries = sorted(state_dir.glob("[0-9]*-*.json")) if state_dir.exists() else []
    previous_sha, passed = None, {}
    for entry in entries:
        item = load_json(entry)
        if item.get("previous_receipt_sha256") != previous_sha or item.get("snapshot_sha256") != snapshot_sha:
            raise ValueError("Broken receipt chain or mixed snapshots")
        previous_sha = file_sha(entry)
        if item["status"] == "passed":
            passed[item["stage"]] = item
    index = STAGES.index(stage)
    if index and STAGES[index - 1] not in passed:
        raise ValueError(f"Cannot run {stage} before {STAGES[index - 1]} passes")
    if stage in passed:
        old = passed[stage]
        if old.get("evidence_sha256") == file_sha(evidence_path) and old.get("artifact_sha256") == artifact_hashes and status == "passed":
            return old
        raise ValueError("A passed stage cannot be overwritten; create a new snapshot revision for changed inputs")
    if stage in {"qa_passed", "committed", "public_verified"}:
        built = passed.get("built", {}).get("artifact_sha256", {})
        if artifact_hashes != built:
            raise ValueError("A retry/release must use the exact built artifact hashes")
    if status == "passed" and stage == "frozen" and evidence.get("integrity_passed") is not True:
        raise ValueError("Frozen stage requires passing snapshot validation evidence")
    if status == "passed" and stage == "built" and evidence.get("artifact_sha256") != artifact_hashes:
        raise ValueError("Build evidence must bind the generated artifact bytes")
    if status == "passed" and stage == "qa_passed" and evidence.get("release_approved") is not True:
        raise ValueError("QA stage requires a passing release-gate receipt")
    if status == "passed" and stage == "public_verified":
        if evidence.get("verified") is not True or not evidence.get("public_pdf_url") or evidence.get("pdf_sha256") != artifact_hashes.get("pdf"):
            raise ValueError("Public verification requires the actual public PDF URL and matching verified digest")
    receipt = {"schema_version": 1, "edition_date": snapshot["edition_date"], "snapshot_sha256": snapshot_sha,
               "dataset_sha256": snapshot["dataset_sha256"], "stage": stage, "status": status,
               "recorded_at": iso_now(), "artifact_sha256": artifact_hashes,
               "evidence_sha256": file_sha(evidence_path), "previous_receipt_sha256": previous_sha,
               "attempt": 1 + sum(load_json(p)["stage"] == stage for p in entries)}
    immutable_json(state_dir / f"{len(entries) + 1:04d}-{stage}-{status}.json", receipt)
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    audit = sub.add_parser("audit-register")
    audit.add_argument("--register", type=Path, required=True)
    audit.add_argument("--previous", type=Path)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--root", type=Path, default=Path.cwd())
    for name in ("register", "previous", "editorial", "coverage", "exceptions"):
        freeze.add_argument("--" + name, type=Path, required=True)
    freeze.add_argument("--input", action="append", default=[], help="Additional immutable input, NAME=PATH")
    freeze.add_argument("--edition", required=True)
    freeze.add_argument("--kind", choices=("scheduled", "recovery", "correction"), default="scheduled")
    freeze.add_argument("--recovery-note", default="")
    freeze.add_argument("--output", type=Path, required=True)
    validate = sub.add_parser("validate")
    validate.add_argument("--root", type=Path, default=Path.cwd())
    validate.add_argument("--snapshot", type=Path, required=True)
    gate = sub.add_parser("gate")
    gate.add_argument("--root", type=Path, default=Path.cwd())
    gate.add_argument("--snapshot", type=Path, required=True)
    gate.add_argument("--qa", type=Path, required=True)
    gate.add_argument("--artifact-root", type=Path, required=True)
    gate.add_argument("--output", type=Path)
    stage = sub.add_parser("record-stage")
    stage.add_argument("--snapshot", type=Path, required=True)
    stage.add_argument("--state-dir", type=Path, required=True)
    stage.add_argument("--stage", choices=STAGES, required=True)
    stage.add_argument("--status", choices=("passed", "failed"), required=True)
    stage.add_argument("--evidence", type=Path, required=True)
    stage.add_argument("--artifact-hashes", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "audit-register":
            result = analyse_register(load_json(args.register), load_json(args.previous) if args.previous else None)
        elif args.command == "freeze":
            paths = {key: getattr(args, key) for key in ("register", "editorial", "coverage", "exceptions")}
            paths["previous_register"] = args.previous
            for additional in args.input:
                name, path = additional.split("=", 1)
                if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name in paths:
                    raise ValueError("Additional input name is invalid or duplicate")
                paths[name] = Path(path)
            # An identical retry reuses the original creation timestamp.
            created = load_json(args.output).get("created_at") if args.output.exists() else None
            result = make_snapshot(args.root, paths, args.edition, args.kind, args.recovery_note, created)
            immutable_json(args.output, result)
        elif args.command == "validate":
            result = validate_snapshot(load_json(args.snapshot), args.root)
        elif args.command == "gate":
            result = release_gate(args.snapshot, args.root, args.qa, args.artifact_root)
            if args.output:
                if args.output.exists():
                    old = load_json(args.output)
                    if {k: v for k, v in old.items() if k != "checked_at"} == {k: v for k, v in result.items() if k != "checked_at"}:
                        result = old
                immutable_json(args.output, result)
        else:
            result = record_stage(args.state_dir, args.snapshot, args.stage, args.status, args.evidence,
                                  load_json(args.artifact_hashes))
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
        return 2 if result.get("errors") or result.get("release_approved") is False else 0
    except (ValueError, OSError, TypeError, KeyError, AttributeError, EOFError) as exc:
        print(json.dumps({"release_approved": False, "release_mode": "blocked", "errors": [str(exc)]}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
