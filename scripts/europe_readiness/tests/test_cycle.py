"""Missing-freeze recovery tests using synthetic datasets and a mocked package validator."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import checkpoint as core
import cycle
from test_checkpoint import dataset, put, record


class CycleRecoveryTests(unittest.TestCase):
    edition = "2026-12-14"
    actual_time = "2026-12-14T12:30:00+00:00"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.production = self.root / cycle.PREFIX
        research = self.production / "research" / self.edition / "r1"
        self.inputs = {
            "register": put(research / "register.json", dataset([record()])),
            "previous_register": put(research / "previous.json", dataset([record()], "2026-12-13")),
            "editorial": put(research / "editorial.json", {"synthetic_fixture": True}),
            "coverage": put(research / "coverage.json", {"status": "complete", "disclosures": []}),
            "exceptions": put(research / "exceptions.json", []),
        }
        self.snapshot_path = research / "snapshot.json"
        self.snapshot = core.make_snapshot(self.root, self.inputs, self.edition, "scheduled",
                                           created_at="2026-12-14T12:15:00Z")
        put(self.snapshot_path, self.snapshot)
        self.candidate_path = self.production / "candidates" / f"{self.edition}.json"
        self.frozen_path = self.production / "frozen" / f"{self.edition}.json"
        self.stage_candidate()
        self.stage_ready()
        self.clock = patch.object(cycle, "now", return_value=self.actual_time).start()
        self.addCleanup(patch.stopall)
        patch.dict(cycle.os.environ, {"GITHUB_RUN_ID": "1234567", "GITHUB_RUN_ATTEMPT": "1"}).start()
        self.validator = patch.object(cycle.subprocess, "run", return_value=
                                      subprocess.CompletedProcess([], 0, "{}", "")).start()

    def stage_candidate(self, path=None, **overrides):
        path = path or self.snapshot_path
        value = {"edition_date": self.edition, "snapshot_path": str(path.relative_to(self.root)),
                 "snapshot_sha256": core.file_sha(path)}
        value.update(overrides)
        put(self.candidate_path, value)

    def stage_ready(self):
        package_path = put(self.production / "packages" / self.edition / "package.json",
                           {"snapshot": core.reference(self.snapshot_path, self.root)})
        put(self.production / "ready.json", {"edition_date": self.edition,
             "package_path": str(package_path.relative_to(self.root)), "package_sha256": core.file_sha(package_path)})

    def frozen(self, **overrides):
        value = {"edition_date": self.edition, "snapshot_path": str(self.snapshot_path.relative_to(self.root)),
                 "snapshot_sha256": core.file_sha(self.snapshot_path),
                 "research_cutoff": self.snapshot["research_cutoff"],
                 "target_cutoff": self.snapshot["scheduled_cutoff"], "frozen_at": "2026-12-14T12:15:00Z"}
        value.update(overrides)
        put(self.frozen_path, value)

    def run_phase(self, phase="build"):
        return cycle.checkpoint(self.root, self.edition, phase)

    def assert_blocked(self, result, message):
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn(message, "; ".join(result["errors"]))
        self.validator.assert_not_called()

    def test_build_recovers_exact_candidate_and_preserves_failed_receipt(self):
        prior = put(self.production / "cycles" / self.edition / "1000-1-freeze.json",
                    {"phase": "freeze", "status": "blocked", "errors": ["Transient missing handoff"]})
        prior_bytes = prior.read_bytes()
        snapshot_bytes = self.snapshot_path.read_bytes()
        candidate_bytes = self.candidate_path.read_bytes()
        result = self.run_phase()
        self.assertEqual(result["status"], "passed", result)
        frozen = core.load_json(self.frozen_path)
        self.assertEqual(frozen["frozen_at"], self.actual_time)
        self.assertEqual(frozen["research_cutoff"], "2026-12-14T07:15:00-05:00")
        self.assertEqual(frozen["snapshot_sha256"], core.file_sha(self.snapshot_path))
        receipt_path = self.root / result["freeze_recovery"]["receipt_path"]
        receipt = core.load_json(receipt_path)
        self.assertEqual(receipt["recorded_at"], self.actual_time)
        self.assertEqual(receipt["trigger_phase"], "build")
        self.assertEqual(receipt["candidate_sha256"], core.file_sha(self.candidate_path))
        self.assertEqual(receipt["frozen_pointer_sha256"], core.file_sha(self.frozen_path))
        self.assertEqual(result["freeze_recovery"]["receipt_sha256"], core.file_sha(receipt_path))
        self.assertFalse(receipt["publication_verified"])
        self.assertFalse(result["publication_verified"])
        self.assertEqual(prior.read_bytes(), prior_bytes)
        self.assertEqual(self.snapshot_path.read_bytes(), snapshot_bytes)
        self.assertEqual(self.candidate_path.read_bytes(), candidate_bytes)
        self.validator.assert_called_once()

    def test_qa_recovers_missing_freeze_without_recursion(self):
        result = self.run_phase("qa")
        self.assertEqual(result["status"], "passed", result)
        receipt = core.load_json(self.root / result["freeze_recovery"]["receipt_path"])
        self.assertEqual(receipt["trigger_phase"], "qa")
        self.assertTrue(receipt["recovered"])
        self.validator.assert_called_once()

    def test_existing_matching_freeze_is_not_rewritten_or_recovered(self):
        self.frozen()
        existing = self.frozen_path.read_bytes()
        self.candidate_path.unlink()
        result = self.run_phase()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(self.frozen_path.read_bytes(), existing)
        self.assertNotIn("freeze_recovery", result)
        self.assertFalse((self.production / "cycles").exists())

    def test_existing_mismatch_is_never_replaced(self):
        self.frozen(snapshot_sha256="0" * 64)
        existing = self.frozen_path.read_bytes()
        self.assert_blocked(self.run_phase(), "FROZEN_INPUT_MISMATCH")
        self.assertEqual(self.frozen_path.read_bytes(), existing)
        self.assertFalse((self.production / "cycles").exists())

    def test_missing_candidate_blocks_without_creating_freeze(self):
        self.candidate_path.unlink()
        self.assert_blocked(self.run_phase(), "RESEARCH_HANDOFF_MISSING")
        self.assertFalse(self.frozen_path.exists())

    def test_candidate_checksum_mismatch_blocks(self):
        self.stage_candidate(snapshot_sha256="0" * 64)
        self.assert_blocked(self.run_phase(), "pointer checksum mismatch")
        self.assertFalse(self.frozen_path.exists())

    def test_valid_alternate_candidate_cannot_replace_approved_snapshot(self):
        alternate = put(self.snapshot_path.parent.parent / "r2" / "snapshot.json", self.snapshot)
        self.stage_candidate(alternate)
        self.assert_blocked(self.run_phase(), "CANDIDATE_MISMATCH")
        self.assertFalse(self.frozen_path.exists())

    def test_wrong_edition_candidate_blocks(self):
        self.stage_candidate(edition_date="2026-12-13")
        self.assert_blocked(self.run_phase(), "wrong edition date")
        self.assertFalse(self.frozen_path.exists())

    def test_changed_source_bytes_cannot_recover(self):
        data = core.load_json(self.inputs["register"])
        data["records"][0]["release_finding"] = "Changed after snapshot"
        put(self.inputs["register"], data)
        self.assert_blocked(self.run_phase(), "SNAPSHOT_INTEGRITY")
        self.assertFalse(self.frozen_path.exists())

    def test_late_cutoff_cannot_be_disguised_as_recovery_of_scheduled_freeze(self):
        put(self.inputs["register"], dataset([record()], cutoff="2026-12-14T07:16:00-05:00"))
        snapshot = core.make_snapshot(self.root, self.inputs, self.edition, "recovery", "Synthetic late cutoff",
                                      "2026-12-14T12:20:00Z")
        snapshot["kind"] = "scheduled"
        del snapshot["snapshot_content_sha256"]
        snapshot["snapshot_content_sha256"] = core.digest(snapshot)
        put(self.snapshot_path, snapshot)
        self.stage_candidate()
        self.stage_ready()
        self.assert_blocked(self.run_phase(), "Scheduled snapshot claims a late")
        self.assertFalse(self.frozen_path.exists())

    def test_recovery_package_does_not_create_scheduled_freeze(self):
        snapshot = core.make_snapshot(self.root, self.inputs, self.edition, "recovery", "Synthetic recovery disclosure",
                                      "2026-12-14T12:20:00Z")
        put(self.snapshot_path, snapshot)
        self.stage_ready()
        self.candidate_path.unlink()
        result = self.run_phase()
        self.assertEqual(result["status"], "passed", result)
        self.assertNotIn("freeze_recovery", result)
        self.assertFalse(self.frozen_path.exists())
        self.validator.assert_called_once()

    def test_freeze_cannot_be_backdated_before_snapshot_or_cutoff(self):
        self.clock.return_value = "2026-12-14T12:14:59+00:00"
        self.assert_blocked(self.run_phase(), "FROZEN_INPUT_TIME")
        self.assertFalse(self.frozen_path.exists())

    def test_invalid_existing_freeze_timestamps_fail_without_mutation(self):
        for invalid in (None, 1, "2026-12-14T12:15:00", "2026-12-14T12:14:00Z", "2026-12-14T12:32:00Z"):
            with self.subTest(frozen_at=invalid):
                self.frozen(frozen_at=invalid)
                existing = self.frozen_path.read_bytes()
                result = self.run_phase()
                self.assertEqual(result["status"], "blocked", result)
                self.assertEqual(self.frozen_path.read_bytes(), existing)
                self.validator.assert_not_called()

    def test_failed_package_qa_preserves_recovered_freeze_but_blocks_phase(self):
        self.validator.return_value = subprocess.CompletedProcess([], 2, "Mandatory QA failed", "")
        result = self.run_phase("qa")
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn("PACKAGE_INTEGRITY", result["errors"][0])
        self.assertTrue(self.frozen_path.exists())
        self.assertTrue((self.root / result["freeze_recovery"]["receipt_path"]).exists())
        self.assertFalse(result["publication_verified"])

    def test_normal_freeze_and_retry_retain_first_actual_timestamp(self):
        first = self.run_phase("freeze")
        self.assertEqual(first["status"], "passed", first)
        existing = self.frozen_path.read_bytes()
        self.clock.return_value = "2026-12-14T12:31:00+00:00"
        second = self.run_phase("freeze")
        self.assertEqual(second["status"], "passed", second)
        self.assertEqual(self.frozen_path.read_bytes(), existing)
        self.validator.assert_not_called()


if __name__ == "__main__":
    unittest.main()
