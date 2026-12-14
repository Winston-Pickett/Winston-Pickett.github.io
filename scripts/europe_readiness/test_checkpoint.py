"""Release-risk tests with synthetic records; never live evidence or editions."""
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
import gzip
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import checkpoint as core


def record(rid="EU-TEST-1", register="Incident", eligibility="dated", day="2026-12-12"):
    return {"id": rid, "date": day, "primary_register": register,
            "sector": core.SECTORS[0], "mechanism": core.MECHANISMS[7] if register == "Incident" else "NA",
            "cause_class": "D1 substantiated non-hostile" if register == "Incident" else "NA",
            "severity": "S2 Limited" if register == "Incident" else "NA", "severity_rationale": "Test impact basis",
            "eligibility": eligibility, "overlap_basis": "Documented effect during current window",
            "release_disposition": "included" if eligibility in core.ADDITIVE else "nonadditive",
            "count_contribution": int(eligibility in core.ADDITIVE), "release_reason": "Fixture disposition",
            "classification_basis": "Fixture classification", "event_date_basis": "Fixture event evidence",
            "release_finding": "Fixture supported core event", "release_sources": ["https://example.org/evidence"],
            "accepted_at": "2026-12-14T07:10:00-05:00"}


def dataset(records, edition="2026-12-14", cutoff=None):
    counts = {name: sum(r["primary_register"] == name and r["eligibility"] in core.ADDITIVE for r in records) for name in core.REGISTERS}
    total = sum(counts.values())
    return {"edition": edition, "window_start": (date.fromisoformat(edition) - timedelta(days=59)).isoformat(),
            "cutoff": cutoff or edition + "T07:15:00-05:00", "identity_count": len(records), "counts": counts,
            "eligibility_counts": dict(Counter(r["eligibility"] for r in records)), "records": records,
            "release_disposition_summary": {"included": total, "nonadditive": len(records) - total}}


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


class RegisterTests(unittest.TestCase):
    def test_only_incidents_enter_both_full_dimension_matrices(self):
        data = dataset([record(), record("OVERLAP", eligibility="overlap", day="2026-09-01"),
                        record("READY", "Readiness"), record("STRATEGIC", "Strategic"),
                        record("PENDING", eligibility="unknown onset disclosure", day="unknown")])
        result = core.analyse_register(data)
        self.assertTrue(result["integrity_passed"], result["errors"])
        self.assertEqual(result["counts"], {"Incident": 2, "Readiness": 1, "Strategic": 1})
        self.assertEqual(len(result["severity_matrix"]), 18)
        self.assertEqual(len(result["mechanism_matrix"]), 15)
        self.assertEqual(sum(sum(row.values()) for row in result["severity_matrix"].values()), 2)
        self.assertEqual(sum(sum(row.values()) for row in result["mechanism_matrix"].values()), 2)
        self.assertEqual(result["dated_incident_ids"], ["EU-TEST-1"])
        self.assertEqual(result["nonadditive"], 1)

    def test_exact_inclusive_calendar_window(self):
        self.assertTrue(core.analyse_register(dataset([record(day="2026-10-16")]))["integrity_passed"])
        bad = core.analyse_register(dataset([record(day="2026-10-15")]))
        self.assertIn("outside the 60-calendar-date window", ";".join(bad["errors"]))
        bad_start = dataset([record()])
        bad_start["window_start"] = "2026-10-15"
        self.assertFalse(core.analyse_register(bad_start)["integrity_passed"])

    def test_duplicates_and_stale_summary_block(self):
        self.assertFalse(core.analyse_register(dataset([record(), record()]))["integrity_passed"])
        data = dataset([record()])
        data["release_disposition_summary"]["included"] = 0
        self.assertIn("Declared release_disposition_summary is stale or unreconciled", core.analyse_register(data)["errors"])

    def test_deleted_historical_identity_cannot_be_aged_off_by_removal(self):
        previous = dataset([record(), record("OLD", eligibility="excluded historical", day="2026-08-01")], "2026-12-13")
        result = core.analyse_register(dataset([record()]), previous)
        self.assertIn("Historical IDs were deleted: OLD", result["errors"])

    def test_reclassification_and_ageoff_reconcile_at_id_level(self):
        old = dataset([record("AGEOFF", day="2026-10-15"), record("PROMOTE", eligibility="nonadditive_pending"),
                       record("RECLASS", "Strategic")], "2026-12-13")
        new = dataset([record("AGEOFF", eligibility="excluded historical", day="2026-10-15"),
                       record("PROMOTE"), record("RECLASS", "Readiness"), record("NEW")])
        result = core.analyse_register(new, old)
        self.assertTrue(result["integrity_passed"], result["errors"])
        self.assertEqual(result["bridge"]["new_ids"], ["NEW"])
        self.assertEqual(result["bridge"]["populations"]["Incident"],
                         {"previous": 1, "additions": ["NEW", "PROMOTE"], "exclusions": ["AGEOFF"], "current": 2})
        self.assertEqual(result["bridge"]["retained_previous_ids"], 3)

    def test_source_date_and_classification_fields_are_required(self):
        row = record()
        row.update(date="unknown", release_sources=[], cause_class="NA")
        errors = core.analyse_register(dataset([row]))["errors"]
        self.assertTrue(any("precise event date" in x for x in errors))
        self.assertTrue(any("evidence URL" in x for x in errors))
        self.assertTrue(any("invalid incident" in x for x in errors))

    def test_secondary_tags_never_change_additive_totals(self):
        row = record()
        row["secondary_sectors"] = list(core.SECTORS)
        row["secondary_mechanisms"] = list(core.MECHANISMS)
        result = core.analyse_register(dataset([row]))
        self.assertEqual(result["counts"]["Incident"], 1)


class ExceptionTests(unittest.TestCase):
    def coverage(self):
        return {"status": "limited", "disclosures": [{"scope": "Country/sector fixture", "what_was_not_assessed":
                "Late operator statement", "reason": "Arrived after editorial cutoff"}]}

    def exception(self):
        return {"id": "LATE-1", "kind": "late_incident", "status": "deferred", "materiality": "not_material",
                "assessment": "Triage found no high-impact consequence in available notice", "reviewer": "Fixture reviewer",
                "disclosure": "Late notice unassessed", "next_action": "Review next edition"}

    def test_nonmaterial_late_research_goes_to_limited_release(self):
        self.assertEqual(core.collection_decision(self.coverage(), [self.exception()]), ("limited-collection", []))

    def test_unassessed_high_impact_cannot_be_silently_dropped(self):
        issue = self.exception()
        issue["materiality"] = "unassessed"
        self.assertEqual(core.collection_decision(self.coverage(), [issue])[0], "blocked")

    def test_missing_exact_collection_disclosure_blocks(self):
        self.assertEqual(core.collection_decision({"status": "limited", "disclosures": []}, [])[0], "blocked")

    def test_minor_visual_cannot_waive_count_or_pdf_failure(self):
        issue = self.exception()
        issue["kind"] = "counts"
        self.assertEqual(core.collection_decision(self.coverage(), [issue])[0], "blocked")

    def test_resolution_needs_evidence(self):
        issue = self.exception()
        issue["status"] = "resolved"
        self.assertEqual(core.collection_decision(self.coverage(), [issue])[0], "blocked")


class SnapshotFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = {
            "register": put(self.root / "current.json", dataset([record()])),
            "previous_register": put(self.root / "previous.json", dataset([record()], "2026-12-13")),
            "editorial": put(self.root / "editorial.json", {"fixture": True}),
            "coverage": put(self.root / "coverage.json", {"status": "complete", "disclosures": []}),
            "exceptions": put(self.root / "exceptions.json", []),
        }

    def freeze(self, kind="scheduled", note=""):
        return core.make_snapshot(self.root, self.paths, "2026-12-14", kind, note, "2026-12-14T12:16:00+00:00")


class SnapshotTests(SnapshotFixture):
    def test_freeze_has_no_publication_success_semantics(self):
        snap = self.freeze()
        self.assertEqual(snap["release_status"], "not_evaluated")
        self.assertTrue(core.validate_snapshot(snap, self.root)["integrity_passed"])
        self.assertEqual(snap["scheduled_cutoff"], "2026-12-14T07:15:00-05:00")

    def test_late_snapshot_requires_truthful_recovery(self):
        data = dataset([record()], cutoff="2026-12-14T07:16:00-05:00")
        put(self.paths["register"], data)
        with self.assertRaisesRegex(ValueError, "misses the 07:15"):
            self.freeze()
        snap = self.freeze("recovery", "Original actual cutoff 07:16; recovered after the deadline")
        self.assertEqual(snap["research_cutoff"], "2026-12-14T07:16:00-05:00")
        self.assertTrue(core.validate_snapshot(snap, self.root)["integrity_passed"])

    def test_new_record_after_cutoff_cannot_enter_scheduled_snapshot(self):
        row = record("NEW")
        row["accepted_at"] = "2026-12-14T07:16:00-05:00"
        put(self.paths["register"], dataset([record(), row]))
        with self.assertRaisesRegex(ValueError, "accepted after cutoff"):
            self.freeze()

    def test_new_record_without_known_acceptance_time_is_not_backdated(self):
        row = record("NEW")
        del row["accepted_at"]
        put(self.paths["register"], dataset([record(), row]))
        with self.assertRaisesRegex(ValueError, "actual accepted_at"):
            self.freeze()
        snap = self.freeze("recovery", "Historical discovery time was not preserved; not a contemporaneous issue")
        self.assertTrue(core.validate_snapshot(snap, self.root)["integrity_passed"])

    def test_changed_register_invalidates_frozen_snapshot(self):
        snap = self.freeze()
        raw = core.load_json(self.paths["register"])
        raw["records"][0]["release_finding"] = "Changed material fact"
        put(self.paths["register"], raw)
        result = core.validate_snapshot(snap, self.root)
        self.assertFalse(result["integrity_passed"])
        self.assertTrue(any("SHA-256 mismatch" in error or "Byte count mismatch" in error for error in result["errors"]))

    def test_snapshot_calculations_cannot_be_edited(self):
        snap = self.freeze()
        snap["analysis"]["counts"]["Incident"] = 99
        result = core.validate_snapshot(snap, self.root)
        self.assertIn("Snapshot content hash mismatch", result["errors"])

    def test_no_path_escape_and_no_json_duplicate_keys(self):
        with self.assertRaises(ValueError):
            core.within(self.root, "../outside.json")
        duplicate = self.root / "dup.json"
        duplicate.write_text('{"id":1,"id":2}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            core.load_json(duplicate)

    def test_immutable_file_allows_identical_retry_only(self):
        target = self.root / "snapshot.json"
        core.immutable_json(target, {"a": 1})
        core.immutable_json(target, {"a": 1})
        with self.assertRaisesRegex(ValueError, "Immutable checkpoint"):
            core.immutable_json(target, {"a": 2})

    def test_compressed_previous_checkpoint_preserves_native_records(self):
        original = self.paths["previous_register"]
        archived = original.with_suffix(".json.gz")
        archived.write_bytes(gzip.compress(original.read_bytes(), mtime=0))
        self.paths["previous_register"] = archived
        snap = self.freeze()
        self.assertTrue(core.validate_snapshot(snap, self.root)["integrity_passed"])
        self.assertEqual(snap["analysis"]["bridge"]["retained_previous_ids"], 1)
        self.assertEqual(snap["files"]["previous_register"]["sha256"], core.file_sha(archived))


class GateTests(SnapshotFixture):
    def make_artifacts(self):
        import fitz
        paths = {}
        for role in ("master_docx", "abbreviated_docx"):
            path = self.root / f"{role}.docx"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
                z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Fixture</w:t></w:r></w:p></w:body></w:document>')
            paths[role] = path
        for role, count in (("pdf", 3), ("abbreviated_pdf", 2)):
            path = self.root / f"{role}.pdf"
            doc = fitz.open()
            for page in range(count):
                doc.new_page().insert_text((72, 72), f"Europe Readiness Daily fixture | Page {page + 1} of {count}")
            doc.save(path)
            doc.close()
            paths[role] = path
        return {key: core.reference(path, self.root) for key, path in paths.items()}

    def prepare_qa(self):
        self.snapshot_path = self.root / "snapshot.json"
        core.immutable_json(self.snapshot_path, self.freeze())
        snap = core.load_json(self.snapshot_path)
        refs = self.make_artifacts()
        hashes = {key: ref["sha256"] for key, ref in refs.items()}
        qa = {"snapshot_sha256": core.file_sha(self.snapshot_path), "dataset_sha256": snap["dataset_sha256"],
              "artifacts": refs, "checks": {}}
        for check in core.REQUIRED_CHECKS:
            evidence = put(self.root / f"{check}-evidence.json", {"synthetic_test_evidence": check})
            qa["checks"][check] = {"status": "passed", "reviewer": "Synthetic test reviewer", "finding": "Synthetic fixture reviewed",
                                   "completed_at": "2026-12-14T12:30:00+00:00", "dataset_sha256": snap["dataset_sha256"],
                                   "artifact_sha256": hashes, "evidence": core.reference(evidence, self.root)}
        qa["checks"]["full_page_visual"].update(pdf_page_count=3, pdf_pages_inspected=[1, 2, 3],
                                               abbreviated_page_count=2, abbreviated_pages_inspected=[1, 2])
        self.qa_path = put(self.root / "qa.json", qa)
        return qa

    def gate(self):
        return core.release_gate(self.snapshot_path, self.root, self.qa_path, self.root)

    def test_hash_bound_complete_qa_is_normal_release_not_public_success(self):
        self.prepare_qa()
        result = self.gate()
        self.assertTrue(result["release_approved"], result["errors"])
        self.assertEqual(result["release_mode"], "normal")
        self.assertEqual(result["public_verification"], "not_performed")
        self.assertEqual(result["artifact_observations"]["pdf"]["page_count"], 3)

    def test_simple_booleans_cannot_certify_inspection(self):
        qa = self.prepare_qa()
        qa["checks"] = {key: True for key in core.REQUIRED_CHECKS}
        put(self.qa_path, qa)
        self.assertFalse(self.gate()["release_approved"])

    def test_inspection_of_subset_or_wrong_page_count_blocks(self):
        qa = self.prepare_qa()
        qa["checks"]["full_page_visual"].update(pdf_page_count=2, pdf_pages_inspected=[1, 2])
        put(self.qa_path, qa)
        self.assertIn("Visual review page count does not match parsed artifact: pdf", self.gate()["errors"])

    def test_evidence_and_artifact_hashes_are_not_reusable_after_mutation(self):
        qa = self.prepare_qa()
        (self.root / "word_pdf_parity-evidence.json").write_text("changed")
        self.assertFalse(self.gate()["release_approved"])
        self.prepare_qa()
        (self.root / "pdf.pdf").write_bytes(b"%PDF-1.7\nbroken")
        result = self.gate()
        self.assertFalse(result["release_approved"])

    def test_rehashed_corrupt_pdf_still_fails_parser(self):
        qa = self.prepare_qa()
        (self.root / "pdf.pdf").write_bytes(b"%PDF-1.7\nbroken")
        qa["artifacts"]["pdf"] = core.reference(self.root / "pdf.pdf", self.root)
        hashes = {key: ref["sha256"] for key, ref in qa["artifacts"].items()}
        for check in qa["checks"].values():
            check["artifact_sha256"] = hashes
        put(self.qa_path, qa)
        errors = self.gate()["errors"]
        self.assertTrue(any("PDF integrity failure" in error for error in errors), errors)


class StageTests(SnapshotFixture):
    def test_retries_are_bound_to_identical_build_and_public_verification(self):
        snapshot = self.root / "snapshot.json"
        core.immutable_json(snapshot, self.freeze())
        sha = core.file_sha(snapshot)
        state = self.root / "state"
        evidence = put(self.root / "frozen-evidence.json", {"snapshot_sha256": sha, "integrity_passed": True})
        core.record_stage(state, snapshot, "frozen", "passed", evidence, {})
        hashes = {key: "a" * 64 for key in core.REQUIRED_ARTIFACTS}
        evidence = put(self.root / "built-evidence.json", {"snapshot_sha256": sha, "artifact_sha256": hashes})
        core.record_stage(state, snapshot, "built", "passed", evidence, hashes)
        evidence = put(self.root / "qa-evidence.json", {"snapshot_sha256": sha, "release_approved": True})
        core.record_stage(state, snapshot, "qa_passed", "passed", evidence, hashes)
        failed = put(self.root / "commit-failure.json", {"snapshot_sha256": sha, "error": "transient network"})
        core.record_stage(state, snapshot, "committed", "failed", failed, hashes)
        evidence = put(self.root / "commit-evidence.json", {"snapshot_sha256": sha, "commit_sha": "a" * 40})
        committed = core.record_stage(state, snapshot, "committed", "passed", evidence, hashes)
        self.assertEqual(committed["attempt"], 2)
        self.assertEqual(len(list(state.glob("*.json"))), 5)
        evidence = put(self.root / "public-evidence.json", {"snapshot_sha256": sha, "verified": False})
        with self.assertRaisesRegex(ValueError, "actual public PDF"):
            core.record_stage(state, snapshot, "public_verified", "passed", evidence, hashes)
        put(evidence, {"snapshot_sha256": sha, "verified": True, "pdf_sha256": "a" * 64,
                       "public_pdf_url": "https://example.org/edition.pdf"})
        final = core.record_stage(state, snapshot, "public_verified", "passed", evidence, hashes)
        again = core.record_stage(state, snapshot, "public_verified", "passed", evidence, hashes)
        self.assertEqual(final, again)
        self.assertEqual(len(list(state.glob("*.json"))), 6)

    def test_out_of_order_stage_cannot_skip_validation(self):
        snapshot = self.root / "snapshot.json"
        core.immutable_json(snapshot, self.freeze())
        evidence = put(self.root / "evidence.json", {"snapshot_sha256": core.file_sha(snapshot)})
        with self.assertRaisesRegex(ValueError, "before"):
            core.record_stage(self.root / "state", snapshot, "committed", "passed", evidence, {})


if __name__ == "__main__":
    unittest.main()
