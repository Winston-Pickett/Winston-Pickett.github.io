#!/usr/bin/env python3
"""Validate and stage an approved Europe release for one atomic Git commit.

Private Word files are certified before handoff. This publisher checks their
hash bindings and review evidence; it does not claim to possess or render them.
It makes no network calls and cannot establish public delivery success.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import re
import sys
import tempfile

try:
    from . import checkpoint as core, verify_public
except ImportError:
    import checkpoint as core
    import verify_public

REGION = "european-readiness"
TITLE = "Europe Readiness Daily"
ORIGIN = "https://winston-pickett.github.io"
PRIVATE_KEYS = {"library_file_id", "drive_file_id", "private_file_id", "folder_id",
                "recipient_email", "delivery_recipients", "private_folder"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def public_safe(value, label="public JSON"):
    if isinstance(value, dict):
        for key, child in value.items():
            require(key.lower() not in PRIVATE_KEYS, f"{label}: private locator/delivery field {key}")
            public_safe(child, label)
    elif isinstance(value, list):
        for child in value:
            public_safe(child, label)
    elif isinstance(value, str):
        require(not any(x in value for x in ("libfile_", "file-inline-libfile_", "oai-library://", "sandbox:",
                                             "drive.google.com/", "docs.google.com/", "file://")),
                f"{label}: private file locator is not permitted")
        require(not value.startswith(("/workspace/", "/mnt/", "/home/", "C:\\", "D:\\")),
                f"{label}: private absolute path is not permitted")


def get_ref(ref, root, label):
    errors = []
    result = core.check_reference(ref, root, label, errors)
    require(not errors and result is not None, "; ".join(errors))
    return result


def safe_region_path(root, value):
    path = core.within(root, value)
    require(path.is_relative_to((root / REGION).resolve()), "Publisher paths must remain inside european-readiness")
    return path


def disclosure_lines(disclosures):
    return [f"{d['scope']}: {d['what_was_not_assessed']} Reason: {d['reason']}" for d in disclosures]


def validate_freeze(root, snapshot_path, snapshot, *, preflight=False):
    """Bind a scheduled release to the cutoff decision, permitting early staging."""
    if snapshot["kind"] != "scheduled":
        return "not_applicable"
    edition = snapshot["edition_date"]
    path = safe_region_path(root, f"{REGION}/production/frozen/{edition}.json")
    if not path.exists():
        require(preflight, "FROZEN_INPUT_MISSING: scheduled release requires the morning cutoff pointer")
        return "unconfirmed"
    frozen = core.load_json(path)
    require(isinstance(frozen, dict), "FROZEN_INPUT_INVALID: cutoff pointer must be an object")
    require(frozen.get("edition_date") == edition, "FROZEN_INPUT_MISMATCH: edition date")
    require(core.within(root, frozen.get("snapshot_path")) == snapshot_path,
            "FROZEN_INPUT_MISMATCH: snapshot path")
    require(frozen.get("snapshot_sha256") == core.file_sha(snapshot_path),
            "FROZEN_INPUT_MISMATCH: snapshot SHA-256")
    require(frozen.get("research_cutoff") == snapshot["research_cutoff"],
            "FROZEN_INPUT_MISMATCH: actual research cutoff")
    require(frozen.get("target_cutoff") == snapshot["scheduled_cutoff"],
            "FROZEN_INPUT_MISMATCH: scheduled cutoff")
    try:
        frozen_at = core.timestamp(frozen["frozen_at"])
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("FROZEN_INPUT_INVALID: frozen_at needs an explicit UTC offset") from exc
    require(max(core.timestamp(snapshot["created_at"]), core.timestamp(snapshot["scheduled_cutoff"]))
            <= frozen_at <= datetime.now(timezone.utc) + timedelta(minutes=1),
            "FROZEN_INPUT_INVALID: frozen_at precedes the snapshot/cutoff or is in the future")
    return "confirmed"


def validate_dated_register_scope(text, records, window_start, window_end):
    """Validate dated appendices separately from legitimate contextual disclosures."""
    headings = ("Appendix A | Incident register", "Appendix B | Readiness register",
                "Appendix C | Strategic register", "Appendix D | Sources and method")
    boundaries = []
    for heading in headings:
        hits = list(re.finditer(r"^[ \t]*" + re.escape(heading) + r"[ \t]*$", text, re.M))
        require(len(hits) == 1, "Missing or ambiguous dated register boundary: " + heading)
        boundaries.append(hits[0])
    require(all(a.end() < b.start() for a, b in zip(boundaries, boundaries[1:])),
            "Dated register boundaries are out of order")
    sections = {kind: text[boundaries[i].end():boundaries[i + 1].start()]
                for i, kind in enumerate(("Incident", "Readiness", "Strategic"))}
    scope = text[boundaries[0].end():boundaries[-1].start()]
    dated = [r for r in records if r["eligibility"] == "dated"]
    require(all(bool(r["count_contribution"]) == (r["eligibility"] == "dated") for r in records),
            "Only dated occurrences may contribute to totals")
    require(all(window_start <= r["date"] <= window_end for r in dated),
            "Occurrence outside reporting window")

    def contains(identifier, body):
        return bool(re.search(r"(?<![\w-])" + re.escape(identifier) + r"(?![\w-])", body))

    require(not any(contains(r["id"], scope) for r in records if r["eligibility"] != "dated"),
            "Non-counted identities must stay outside dated registers")
    missing = [r["id"] for r in dated
               if not contains(r["id"], sections.get(r["primary_register"], ""))]
    require(not missing, "PDF omits dated identities from their assigned registers: " + ", ".join(missing[:12]))


def validate_ready(root, ready_path, expected_date=None, *, preflight=False):
    root = root.resolve()
    ready = core.load_json(ready_path)
    require(isinstance(ready, dict), "Ready pointer must be an object")
    package_path = safe_region_path(root, ready.get("package_path"))
    require(core.file_sha(package_path) == ready.get("package_sha256"), "Ready pointer package SHA-256 mismatch")
    package = core.load_json(package_path)
    public_safe(package, "package")
    require(package.get("schema_version") == 1 and package.get("publication") == TITLE, "Wrong package schema/publication")
    edition = package.get("edition_date")
    require(date.fromisoformat(edition).isoformat() == edition == ready.get("edition_date"), "Ready/package edition date mismatch")
    if expected_date:
        require(edition == expected_date, f"Ready edition {edition} differs from expected {expected_date}")
    paths = {name: get_ref(package.get(name), root, name) for name in ("snapshot", "gate_receipt", "qa_attestation", "pdf")}
    require(all(path.is_relative_to((root / REGION).resolve()) for path in paths.values()), "Public package inputs must be European repository paths")
    snapshot, gate, qa = (core.load_json(paths[k]) for k in ("snapshot", "gate_receipt", "qa_attestation"))
    for label, obj in (("snapshot", snapshot), ("gate receipt", gate), ("QA attestation", qa)):
        public_safe(obj, label)
    validation = core.validate_snapshot(snapshot, root)
    require(validation.get("integrity_passed") is True, "Snapshot integrity failed: " + "; ".join(validation.get("errors", [])))
    require(snapshot.get("edition_date") == edition, "Snapshot/package edition date mismatch")
    freeze_status = validate_freeze(root, paths["snapshot"], snapshot, preflight=preflight)
    require(gate.get("release_approved") is True and gate.get("errors") == [], "Package has no passed release gate")
    require(gate.get("edition_date") == edition and gate.get("release_mode") in {"normal", "limited-collection"}, "Unapproved release mode or gate date")
    require(gate["release_mode"] == validation["collection_mode"], "Gate collection mode differs from frozen snapshot")
    snapshot_hash, dataset_hash = core.file_sha(paths["snapshot"]), snapshot["dataset_sha256"]
    for obj, name in ((gate, "gate"), (qa, "QA")):
        require(obj.get("snapshot_sha256") == snapshot_hash and obj.get("dataset_sha256") == dataset_hash,
                f"{name} is not bound to the exact snapshot and dataset")
    require(gate.get("qa_sha256") == core.file_sha(paths["qa_attestation"]), "Gate QA attestation digest mismatch")
    artifacts = qa.get("artifacts", {})
    hashes = {name: ref.get("sha256") for name, ref in artifacts.items()}
    require(hashes == gate.get("artifact_sha256"), "Gate/private artifact hash bindings differ from QA")
    for name in core.REQUIRED_ARTIFACTS:
        require(name in artifacts, f"Missing certified private artifact: {name}")
    for name, ref in artifacts.items():
        require(isinstance(ref.get("path"), str) and Path(ref["path"]).name == ref["path"] and ref["path"] not in {".", ".."},
                f"QA artifact {name} must use only a basename, never a private location")
        require(core.HEX64.fullmatch(str(ref.get("sha256", ""))) and type(ref.get("bytes")) is int and ref["bytes"] > 0,
                f"QA artifact {name} needs exact hash and positive byte count")
    require(hashes["pdf"] == package["pdf"]["sha256"] and artifacts["pdf"]["bytes"] == paths["pdf"].stat().st_size,
            "Public PDF differs from the Word-derived PDF that passed the gate")
    evidence_root = safe_region_path(root, package.get("evidence_root"))
    created = core.timestamp(snapshot["created_at"])
    gate_time = core.timestamp(gate["checked_at"])
    require(created <= gate_time <= datetime.now(timezone.utc) + timedelta(minutes=1), "Invalid release gate timestamp")
    for name in core.REQUIRED_CHECKS:
        check = qa.get("checks", {}).get(name, {})
        require(check.get("status") == "passed" and check.get("reviewer") and check.get("finding"), f"Mandatory QA incomplete: {name}")
        require(check.get("artifact_sha256") == hashes and check.get("dataset_sha256") == dataset_hash, f"QA check {name} has stale private artifact/data bindings")
        require(created <= core.timestamp(check.get("completed_at", "")) <= gate_time, f"QA check {name} timing is invalid")
        evidence_ref = check.get("evidence", {})
        require(Path(evidence_ref.get("path", "")).name == evidence_ref.get("path"), f"{name} evidence must use a basename")
        evidence = get_ref(evidence_ref, evidence_root, f"{name} evidence")
        require(evidence.name.endswith((".json", ".json.gz")), "Public review evidence must be structured JSON")
        public_safe(core.load_json(evidence), f"{name} evidence")
    for ref in snapshot["files"].values():
        public_safe(core.load_json(get_ref(ref, root, "frozen input")), "frozen input")
    parsed = gate.get("artifact_observations", {}).get("pdf", {})
    pages = parsed.get("page_count")
    require(type(pages) is int and pages > 0 and parsed.get("parse") == "passed", "Gate lacks independently parsed PDF page count")
    pdf_entry = {"date": edition, "sha256": hashes["pdf"], "bytes": paths["pdf"].stat().st_size, "pages": pages}
    pdf_observation = verify_public.validate_pdf(paths["pdf"].read_bytes(), pdf_entry)
    visual = qa["checks"]["full_page_visual"]
    for key in ("pdf", "abbreviated"):
        count = visual.get(key + "_page_count")
        require(type(count) is int and count > 0 and visual.get(key + "_pages_inspected") == list(range(1, count + 1)), f"Incomplete readable-size visual review: {key}")
    require(visual["pdf_page_count"] == pages, "Visual review count differs from actual PDF")
    observed_abbreviated = gate.get("artifact_observations", {}).get("abbreviated_pdf", {}).get("page_count")
    if observed_abbreviated is not None:
        require(observed_abbreviated == visual["abbreviated_page_count"], "Abbreviated visual page count mismatch")
    import pymupdf
    with pymupdf.open(paths["pdf"]) as pdf:
        text = re.sub(r"\s*-\s*", "-", "\n".join(page.get_text() for page in pdf))
    register = core.load_json(core.within(root, snapshot["files"]["register"]["path"]))
    records = register["records"]
    if register.get("public_scope") == "dated_with_continuing_impacts":
        validate_dated_register_scope(text, records, snapshot["analysis"]["window_start"],
                                      snapshot["analysis"]["window_end"])
    else:
        missing = [r["id"] for r in records if not re.search(r"(?<![\w-])" + re.escape(r["id"]) + r"(?![\w-])", text)]
        require(not missing, "PDF omits preserved register identities: " + ", ".join(missing[:12]))
    meta = package.get("metadata", {})
    require(meta.get("title", TITLE) == TITLE and isinstance(meta.get("summary"), str) and meta["summary"].strip(), "Missing or incorrect publication metadata")
    require(meta.get("publication_type") == snapshot["kind"] and meta.get("research_cutoff") == snapshot["research_cutoff"], "Metadata misstates actual cutoff or publication type")
    coverage = core.load_json(core.within(root, snapshot["files"]["coverage"]["path"]))
    require(gate.get("collection_disclosures") == coverage.get("disclosures", []), "Gate collection disclosures differ from frozen coverage")
    limits = meta.get("collection_limitations", [])
    require(isinstance(limits, list) and all(isinstance(x, str) and x.strip() for x in limits), "Invalid collection limitation list")
    if gate["release_mode"] == "limited-collection":
        require(limits and set(disclosure_lines(gate["collection_disclosures"])).issubset(limits), "Limited collection must disclose every frozen assessment gap")
    if snapshot["kind"] != "scheduled":
        require(meta.get("recovery_disclosure") == snapshot["recovery_disclosure"] and bool(meta["recovery_disclosure"].strip()), "Recovery/correction timing disclosure is missing or changed")
    return {"root": root, "ready": ready, "package": package, "paths": paths, "snapshot": snapshot,
            "gate": gate, "qa": qa, "pdf": pdf_observation, "metadata": meta,
            "publication_ready": freeze_status != "unconfirmed", "frozen_snapshot_status": freeze_status}


def summary(context):
    return {"release_approved": context["publication_ready"], "package_integrity_passed": True,
            "publication_ready": context["publication_ready"], "frozen_snapshot_status": context["frozen_snapshot_status"],
            "edition_date": context["package"]["edition_date"],
            "pdf_sha256": context["pdf"]["sha256"], "snapshot_sha256": context["gate"]["snapshot_sha256"],
            "publication_type": context["snapshot"]["kind"], "release_mode": context["gate"]["release_mode"],
            "package_sha256": context["ready"]["package_sha256"], "public_verification": "not_performed"}


def replace_once(pattern, replacement, text, label):
    result, count = re.subn(pattern, lambda match: replacement(match) if callable(replacement) else replacement, text, flags=re.S)
    require(count == 1, f"Expected one {label}; found {count}. Preserve the page for recovery.")
    return result


def edition_label(edition):
    d = date.fromisoformat(edition)
    return d.strftime("%A, %B ") + str(d.day) + d.strftime(", %Y")


def page_main(entry, meta):
    label, d = edition_label(entry["date"]), entry["date"]
    limits = "".join(f"<li>{escape(x)}</li>" for x in entry["collection_limitations"])
    disclosure = f'<p><strong>Limited-collection edition.</strong></p><ul>{limits}</ul>' if limits else ""
    timing = f'<p><strong>{escape(entry["publication_type"].capitalize())} edition.</strong> {escape(entry.get("recovery_disclosure", ""))}</p>' if entry["publication_type"] != "scheduled" else ""
    metrics = f'{entry["pages"]} pages · {entry["incident_records"]} incidents · {entry["readiness_records"]} readiness · {entry["strategic_records"]} strategic'
    return f'''<main id="main-content">
<section class="er-edition-hero"><div class="er-shell"><a class="er-back" href="/{REGION}/">← European Readiness</a>
<p class="er-eyebrow">Public-source awareness &amp; planning</p><h1>{TITLE}</h1>
<p class="er-edition-date"><time datetime="{d}">{label}</time></p>
<p class="er-publication-url"><strong>Full publication:</strong> <a href="{ORIGIN}/{REGION}/">{ORIGIN}/{REGION}/</a></p>
<p class="er-edition-subtitle">Verified preparations, escalation signals, and fact checks</p>
<div class="er-edition-meta"><span>Prepared by Winston Pickett</span><span>{metrics}</span><span>Actual research cutoff: {escape(entry['research_cutoff'])}</span></div>
<div class="er-actions"><a class="er-button er-button-gold" id="pdf-open" href="{entry['pdf']}" target="_blank" rel="noopener">Open complete PDF ↗</a><a class="er-link-light" href="{entry['pdf']}" download>Download this edition ↓</a></div></div></section>
<section class="er-shell er-edition-intro"><div><p class="er-eyebrow">Inside this edition</p><h2>Verified developments and business exposure.</h2></div><div><p>{escape(meta['summary'])}</p>{timing}{disclosure}
<p>Rolling window: {entry['window_start']} through {entry['window_end']}, inclusive. {entry['retained_records']} entries counted. The research archive retains {entry['nonadditive_records']} other records outside the totals. Collection counts are not a continental incident rate.</p></div></section>
<section class="er-shell er-report-section" aria-labelledby="report-title"><div class="er-report-heading"><h2 id="report-title">Read the complete report</h2><a href="{entry['pdf']}" target="_blank" rel="noopener">Open PDF in a new tab ↗</a></div>
<p class="er-viewer-help">The complete {entry['pages']}-page Word-derived PDF is embedded below. If the reader is unavailable, open or download the PDF.</p>
<object class="er-pdf" data="{entry['pdf']}#view=FitH" type="application/pdf" aria-label="{TITLE} {d}"><div class="er-pdf-fallback"><a class="er-button" href="{entry['pdf']}">Open full PDF ↗</a></div></object></section>
<section class="er-shell er-record"><h2>Edition details</h2><dl><div><dt>Actual research cutoff</dt><dd>{escape(entry['research_cutoff'])}</dd></div><div><dt>Prepared for release</dt><dd>{entry['prepared_for_release_at']}</dd></div><div><dt>Full PDF</dt><dd>{entry['pages']} pages · {entry['bytes']:,} bytes</dd></div></dl>
<details><summary>Integrity and provenance</summary><p>Word-derived PDF matched the approved release-gate artifact. The complete and abbreviated Word files remain private. Mandatory editorial, reconciliation, full-page inspection, map, navigation and parity evidence is bound to this exact research snapshot and artifact package.</p>
<p>PDF SHA-256: <code>{entry['sha256']}</code></p><p><a href="/{entry['package_path']}">Versioned release package</a></p></details>
<p>Public-source awareness and planning brief. Not an official intelligence bulletin.</p><a class="er-inline-link" href="/{REGION}/#archive">Return to the archive →</a></section></main>'''


def dated_page(template, entry, meta):
    result = replace_once(r"<main\b[^>]*id=[\"']main-content[\"'][^>]*>.*?</main>", page_main(entry, meta), template, "dated-page main")
    result = replace_once(r"<title>.*?</title>", f"<title>{TITLE}: {edition_label(entry['date'])} | Winston Pickett</title>", result, "page title")
    for pattern, replacement in (
        (r'<link rel="canonical" href="[^"]*"\s*/?>', f'<link rel="canonical" href="{ORIGIN}{entry["page"]}">'),
        (r'<meta property="og:url" content="[^"]*"\s*/?>', f'<meta property="og:url" content="{ORIGIN}{entry["page"]}">'),
        (r'<meta property="og:title" content="[^"]*"\s*/?>', f'<meta property="og:title" content="{TITLE}: {edition_label(entry["date"])} | Winston Pickett">'),
        (r'<meta name="description" content="[^"]*"\s*/?>', f'<meta name="description" content="{escape(meta["summary"], quote=True)}">'),
        (r'<meta property="og:description" content="[^"]*"\s*/?>', f'<meta property="og:description" content="{escape(meta["summary"], quote=True)}">'),
    ):
        result = replace_once(pattern, replacement, result, "dated-page metadata")
    return result


def archive_row(entry, meta):
    note = " · Limited collection" if entry["status"] == "limited-collection" else ""
    return f'<tr><th scope="row"><time datetime="{entry["date"]}">{edition_label(entry["date"])}</time></th><td><a href="{entry["page"]}">{TITLE} →</a><span class="er-table-note">{escape(meta["summary"])}</span></td><td><a href="{entry["pdf"]}" download>PDF ↓</a><span class="er-table-note">{entry["pages"]} pages{note}</span></td></tr>'


def update_home(home, entry, meta, is_latest):
    if is_latest:
        def hero(match):
            return replace_once(r'<a\b([^>]*?)href="[^"]+"([^>]*?)>Read the latest edition(.*?)</a>',
                                lambda m: f'<a{m[1]}href="{entry["page"]}"{m[2]}>Read the latest edition{m[3]}</a>', match[0], "hero latest link")
        home = replace_once(r'<section class="er-hero[^"]*"[^>]*>.*?</section>', hero, home, "European hero")
        d = date.fromisoformat(entry["date"])
        label = edition_label(entry["date"])
        limitation = " Limited-collection edition." if entry["status"] == "limited-collection" else ""
        card = f'<article class="er-latest-card"><div class="er-date-tile" aria-label="{label}"><span>{d.strftime("%B")}</span><strong>{d.day}</strong><span>{d.year}</span></div><div class="er-card-copy"><p class="er-label">{TITLE}</p><h3><a href="{entry["page"]}">{label}</a></h3><p>{escape(meta["summary"])}{limitation}</p><p class="er-meta">{entry["pages"]} pages · {entry["incident_records"]} incidents · {entry["retained_records"]} entries counted</p></div><div class="er-card-actions"><a class="er-button" href="{entry["page"]}">Read this edition →</a><a class="er-download" href="{entry["pdf"]}" download>Download PDF ↓</a></div></article>'
        home = replace_once(r'<article class="er-latest-card"[^>]*>.*?</article>', card, home, "latest card")
    def archive(match):
        opening, body, closing = match.groups()
        rows = re.findall(r"<tr\b[^>]*>.*?</tr>", body, re.S)
        remaining, inserted, matches = [], False, 0
        for row in rows:
            found = re.search(r'<time\b[^>]*datetime="(\d{4}-\d{2}-\d{2})"', row)
            row_date = found[1] if found else ""
            if row_date == entry["date"]:
                matches += 1
                continue
            if not inserted and row_date < entry["date"]:
                remaining.append(archive_row(entry, meta)); inserted = True
            remaining.append(row)
        require(matches <= 1, "Duplicate edition rows in prior archive")
        if not inserted:
            remaining.append(archive_row(entry, meta))
        return opening + "".join(remaining) + closing
    return replace_once(r'(<table class="er-archive"[^>]*>.*?<tbody>)(.*?)(</tbody>)', archive, home, "archive body")


def apply_transaction(root, changes):
    changes = {path: body for path, body in changes.items() if not path.exists() or path.read_bytes() != body}
    originals = {path: path.read_bytes() if path.exists() else None for path in changes}
    installed = []
    try:
        with tempfile.TemporaryDirectory(prefix="europe-release-", dir=root) as temp:
            for index, (path, body) in enumerate(changes.items()):
                staged = Path(temp) / str(index)
                staged.write_bytes(body)
                path.parent.mkdir(parents=True, exist_ok=True)
            for index, path in enumerate(changes):
                os.replace(Path(temp) / str(index), path)
                installed.append(path)
    except Exception:
        for path in reversed(installed):
            if originals[path] is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(originals[path])
        raise
    return sorted(path.relative_to(root).as_posix() for path in changes)


def publish(root, ready_path, expected_date):
    context = validate_ready(root, ready_path, expected_date)
    root, snapshot, meta = context["root"], context["snapshot"], context["metadata"]
    manifest_path, home_path = root / REGION / "editions.json", root / REGION / "index.html"
    manifest = core.load_json(manifest_path)
    require(manifest.get("publication") == TITLE and isinstance(manifest.get("editions"), list) and manifest["editions"], "Existing European manifest is unavailable")
    edition, old_entries = snapshot["edition_date"], manifest["editions"]
    old = [e for e in old_entries if e["date"] == edition]
    require(len(old) <= 1, "Duplicate edition in prior manifest")
    same_package = bool(old and old[0].get("package_sha256") == context["ready"]["package_sha256"])
    is_latest = edition >= max(e["date"] for e in old_entries)
    if same_package:
        try:
            analysis = snapshot["analysis"]
            bindings = {"sha256": context["pdf"]["sha256"], "pages": context["pdf"]["pages"], "bytes": context["pdf"]["bytes"],
                        "incident_records": analysis["counts"]["Incident"], "readiness_records": analysis["counts"]["Readiness"],
                        "strategic_records": analysis["counts"]["Strategic"], "retained_records": sum(analysis["counts"].values()),
                        "historical_identities": analysis["identity_count"], "nonadditive_records": analysis["nonadditive"],
                        "snapshot_sha256": context["gate"]["snapshot_sha256"], "dataset_sha256": snapshot["dataset_sha256"],
                        "qa_sha256": context["gate"]["qa_sha256"], "research_cutoff": snapshot["research_cutoff"],
                        "publication_type": snapshot["kind"], "collection_limitations": meta.get("collection_limitations", [])}
            require(all(old[0].get(key) == value for key, value in bindings.items()), "Previously staged manifest metadata has changed")
            verify_public.validate_manifest(manifest_path.read_bytes(), date.fromisoformat(edition), ORIGIN,
                                            context["pdf"]["sha256"], not is_latest)
            verify_public.validate_home(home_path.read_bytes(), old[0], ORIGIN, not is_latest)
            verify_public.validate_dated_page(safe_region_path(root, old[0]["page"].lstrip("/") + "index.html").read_bytes(), old[0], ORIGIN)
            if core.file_sha(safe_region_path(root, old[0]["pdf"].lstrip("/"))) == context["pdf"]["sha256"]:
                return {**summary(context), "changed_files": [], "idempotent": True,
                        "is_latest": is_latest, "historical_only": not is_latest,
                        "dated_page_url": ORIGIN + old[0]["page"], "public_pdf_url": ORIGIN + old[0]["pdf"]}
        except (OSError, ValueError, verify_public.VerificationFailure):
            pass  # Repair missing/stale delivery files from the identical approved package.
    require(not old or same_package or snapshot["kind"] == "correction", "Replacing a same-date edition requires an explicitly labeled correction")
    changes = {}
    prior_revision = None
    if old and not same_package:
        previous = old[0]
        revision = f"{REGION}/revisions/{edition}/{core.digest(previous)[:16]}"
        for source, target in ((previous["pdf"].lstrip("/"), revision + "/" + Path(previous["pdf"]).name),
                               (previous["page"].lstrip("/") + "index.html", revision + "/original-page.html")):
            data = safe_region_path(root, source).read_bytes()
            target_path = safe_region_path(root, target)
            require(not target_path.exists() or target_path.read_bytes() == data, "Immutable prior revision collision")
            changes[target_path] = data
        original_page = safe_region_path(root, previous["page"].lstrip("/") + "index.html").read_text()
        archived_page = original_page.replace(previous["pdf"], "/" + revision + "/" + Path(previous["pdf"]).name)
        archived_page = archived_page.replace(ORIGIN + previous["page"], ORIGIN + "/" + revision + "/")
        viewer_path = safe_region_path(root, revision + "/index.html")
        require(not viewer_path.exists() or viewer_path.read_text() == archived_page, "Immutable prior reader collision")
        changes[viewer_path] = archived_page.encode()
        original_entry = json.dumps(previous, ensure_ascii=False, sort_keys=True, indent=2).encode() + b"\n"
        target = safe_region_path(root, revision + "/manifest-entry.json")
        require(not target.exists() or target.read_bytes() == original_entry, "Immutable prior manifest collision")
        changes[target] = original_entry
        prior_revision = {"manifest_entry": "/" + revision + "/manifest-entry.json", "sha256": previous["sha256"],
                          "pdf": "/" + revision + "/" + Path(previous["pdf"]).name, "page": "/" + revision + "/"}
    analysis = snapshot["analysis"]
    entry = {"date": edition, "title": TITLE, "page": f"/{REGION}/{edition}/",
             "pdf": f"/{REGION}/editions/Europe_Readiness_Daily_{edition}.pdf",
             **{k: context["pdf"][k] for k in ("pages", "bytes", "sha256")},
             "status": "limited-collection" if context["gate"]["release_mode"] == "limited-collection" else "final",
             "window_start": analysis["window_start"], "window_end": analysis["window_end"],
             "incident_records": analysis["counts"]["Incident"], "readiness_records": analysis["counts"]["Readiness"],
             "strategic_records": analysis["counts"]["Strategic"], "retained_records": sum(analysis["counts"].values()),
             "historical_identities": analysis["identity_count"], "nonadditive_records": analysis["nonadditive"],
             "research_cutoff": snapshot["research_cutoff"], "publication_type": snapshot["kind"],
             "recovery_disclosure": snapshot["recovery_disclosure"], "collection_limitations": meta.get("collection_limitations", []),
             "snapshot_sha256": context["gate"]["snapshot_sha256"], "dataset_sha256": snapshot["dataset_sha256"],
             "qa_sha256": context["gate"]["qa_sha256"], "package_path": context["ready"]["package_path"],
             "package_sha256": context["ready"]["package_sha256"],
             "prepared_for_release_at": old[0]["prepared_for_release_at"] if same_package else core.iso_now(),
             "format_certified": True, "critical_checks_passed": True, "public_verification": "see_independent_receipt",
             "verification_workflow": "https://github.com/Winston-Pickett/Winston-Pickett.github.io/actions/workflows/europe-readiness-public-verification.yml"}
    if prior_revision:
        entry["previous_revision"] = prior_revision
    elif same_package and old[0].get("previous_revision"):
        entry["previous_revision"] = old[0]["previous_revision"]
    if meta.get("rendering_environment"):
        entry["rendering_environment"] = meta["rendering_environment"]
    templates = [safe_region_path(root, e["page"].lstrip("/") + "index.html") for e in old_entries]
    template_path = next((path for path in templates if path.is_file()), None)
    require(template_path is not None, "No preserved European reader template is available")
    template = template_path.read_text()
    page = dated_page(template, entry, meta)
    home = update_home(home_path.read_text(), entry, meta, is_latest)
    manifest["editions"] = sorted([e for e in old_entries if e["date"] != edition] + [entry], key=lambda e: e["date"], reverse=True)
    verify_public.validate_dated_page(page.encode(), entry, ORIGIN)
    verify_public.validate_home(home.encode(), entry, ORIGIN, historical=not is_latest)
    changes.update({safe_region_path(root, entry["pdf"].lstrip("/")): context["paths"]["pdf"].read_bytes(),
                    safe_region_path(root, entry["page"].lstrip("/") + "index.html"): page.encode(),
                    home_path: home.encode(), manifest_path: json.dumps(manifest, ensure_ascii=False, indent=2).encode() + b"\n"})
    changed = apply_transaction(root, changes)
    return {**summary(context), "changed_files": changed, "idempotent": False, "is_latest": is_latest,
            "historical_only": not is_latest,
            "dated_page_url": ORIGIN + entry["page"], "public_pdf_url": ORIGIN + entry["pdf"],
            "status": "staged_for_atomic_git_commit"}


def stage(args):
    root, destination = args.root.resolve(), safe_region_path(args.root, args.package_dir)
    meta = core.load_json(args.metadata)
    snapshot, gate, qa = core.load_json(args.snapshot), core.load_json(args.gate_receipt), core.load_json(args.qa_attestation)
    require(gate.get("release_approved") is True, "Cannot stage a failed release gate")
    for obj in (snapshot, gate, qa, meta):
        public_safe(obj)
    evidence_dir = destination / "evidence"
    to_copy = [(args.gate_receipt, destination / "gate.json"), (args.qa_attestation, destination / "qa.json"), (args.pdf, destination / "payload.pdf")]
    for check in qa.get("checks", {}).values():
        ref = check.get("evidence", {})
        source = get_ref(ref, args.evidence_root, "QA evidence")
        require(Path(ref["path"]).name == ref["path"], "QA evidence paths must be basenames")
        require(source.name.endswith((".json", ".json.gz")), "Only public JSON review evidence can be staged")
        public_safe(core.load_json(source), "QA evidence")
        to_copy.append((source, evidence_dir / source.name))
    for source, target in to_copy:
        data = source.read_bytes()
        require(not target.exists() or target.read_bytes() == data, "Immutable staged artifact already exists with different bytes")
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(data)
    meta.setdefault("title", TITLE)
    meta.setdefault("publication_type", snapshot["kind"])
    meta.setdefault("research_cutoff", snapshot["research_cutoff"])
    meta.setdefault("recovery_disclosure", snapshot["recovery_disclosure"])
    meta.setdefault("collection_limitations", disclosure_lines(gate.get("collection_disclosures", [])))
    package = {"schema_version": 1, "publication": TITLE, "edition_date": snapshot["edition_date"],
               "snapshot": core.reference(args.snapshot, root), "gate_receipt": core.reference(destination / "gate.json", root),
               "qa_attestation": core.reference(destination / "qa.json", root), "pdf": core.reference(destination / "payload.pdf", root),
               "evidence_root": evidence_dir.relative_to(root).as_posix(), "metadata": meta}
    package_path = destination / "package.json"
    core.immutable_json(package_path, package)
    ready = {"edition_date": snapshot["edition_date"], "package_path": package_path.relative_to(root).as_posix(), "package_sha256": core.file_sha(package_path)}
    with tempfile.TemporaryDirectory() as temp:
        trial = Path(temp) / "ready.json"
        trial.write_text(json.dumps(ready))
        context = validate_ready(root, trial, snapshot["edition_date"], preflight=True)
    args.ready.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.ready.with_suffix(".tmp")
    temporary.write_text(json.dumps(ready, indent=2) + "\n")
    os.replace(temporary, args.ready)
    return {**summary(context), "ready": str(args.ready), "package_path": ready["package_path"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "publish", "stage"):
        command = commands.add_parser(name)
        command.add_argument("--root", type=Path, required=True)
        command.add_argument("--ready", type=Path, required=True)
        command.add_argument("--output", type=Path)
        if name != "stage":
            command.add_argument("--expected-date", required=name == "publish")
            if name == "validate":
                command.add_argument("--preflight", action="store_true", help="Check package integrity before the scheduled cutoff; never authorizes publication without its frozen pointer")
        else:
            for option in ("snapshot", "gate-receipt", "qa-attestation", "pdf", "evidence-root", "metadata"):
                command.add_argument("--" + option, type=Path, required=True)
            command.add_argument("--package-dir", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "stage":
            result = stage(args)
        elif args.command == "publish":
            result = publish(args.root, args.ready, args.expected_date)
        else:
            result = {**summary(validate_ready(args.root, args.ready, args.expected_date, preflight=args.preflight)), "changed_files": []}
        status = 0
    except (ValueError, KeyError, TypeError, OSError, verify_public.VerificationFailure) as exc:
        result = {"release_approved": False, "publication_ready": False, "status": "blocked", "stage": "public_package_validation" if args.command != "publish" else "publication_staging",
                  "errors": [str(exc)], "changed_files": [], "public_verification": "not_performed"}
        status = 2
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    sys.exit(main())
