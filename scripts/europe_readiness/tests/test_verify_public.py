"""Release-integrity regression tests with real, small PDF files in memory."""

from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf


MODULE_PATH = Path(__file__).resolve().parents[1] / "verify_public.py"
SPEC = importlib.util.spec_from_file_location("europe_verify_public", MODULE_PATH)
verifier = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = verifier
SPEC.loader.exec_module(verifier)

ORIGIN = "https://winston-pickett.github.io"
ISSUE = date(2026, 12, 14)


def make_pdf(edition="2026-12-14", pages=2, blank_last=False):
    with pymupdf.open() as document:
        for number in range(1, pages + 1):
            page = document.new_page()
            if blank_last and number == pages:
                continue
            page.insert_text((40, 40), f"Europe Readiness Daily | {edition}")
            page.insert_text((40, 70), "Public-source awareness and planning brief. Not an official intelligence bulletin.")
            page.insert_text((40, 100), f"Page {number} of {pages}")
        return document.tobytes()


def make_entry(pdf=None):
    pdf = make_pdf() if pdf is None else pdf
    return {"date": "2026-12-14", "title": "Europe Readiness Daily", "status": "final",
            "page": "/european-readiness/2026-12-14/",
            "pdf": "/european-readiness/editions/Europe_Readiness_Daily_2026-12-14.pdf",
            "pages": 2, "bytes": len(pdf), "sha256": hashlib.sha256(pdf).hexdigest(),
            "window_start": "2026-10-16", "window_end": "2026-12-14",
            "incident_records": 182, "readiness_records": 40, "strategic_records": 130,
            "retained_records": 352, "historical_identities": 497, "nonadditive_records": 145}


def archive_row(entry):
    return (f'<tr><th><time datetime="{entry["date"]}">{entry["date"]}</time></th>'
            f'<td><a href="{entry["page"]}">Read</a></td>'
            f'<td><a href="{entry["pdf"]}">PDF</a><span>{entry["pages"]} pages</span></td></tr>')


def home_html(entry, older_rows=""):
    return (f'<html><body><a href="{entry["page"]}">Read the latest edition</a>'
            f'<a href="#latest">Latest edition</a><section id="latest">'
            f'<a href="{entry["page"]}">Read</a><a href="{entry["pdf"]}">PDF</a>'
            f'<p>{entry["pages"]} pages</p></section><table class="er-archive">'
            f'<tbody>{archive_row(entry)}{older_rows}</tbody></table></body></html>').encode()


def dated_html(entry):
    caveats = ""
    if entry["status"] != "final":
        caveats = "Limited-collection edition. " + " ".join(entry.get("collection_limitations", []))
    return (f'<html><head><link rel="canonical" href="{ORIGIN}{entry["page"]}"></head>'
            f'<body><time datetime="{entry["date"]}">{entry["date"]}</time>'
            f'<a href="{entry["pdf"]}">Open PDF</a><object data="{entry["pdf"]}#view=FitH"></object>'
            f'<p>{entry["pages"]}-page Word-derived PDF.</p><p>{entry["sha256"]}</p>'
            f'<p>{caveats}</p></body></html>').encode()


class Site:
    def __init__(self, entry=None, pdf=None):
        self.pdf = make_pdf() if pdf is None else pdf
        self.entry = deepcopy(make_entry(self.pdf) if entry is None else entry)
        self.manifest = {"publication": "Europe Readiness Daily", "editions": [self.entry]}
        self.home = home_html(self.entry)
        self.page = dated_html(self.entry)
        self.calls = []
        self.failures = {}

    def fetch(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url in self.failures:
            failure = self.failures[url]
            if isinstance(failure, list):
                failure = failure.pop(0) if failure else None
            if failure is not None:
                raise failure
        if url.endswith("/editions.json"):
            return verifier.Response(json.dumps(self.manifest).encode(), url, "application/json")
        if url == ORIGIN + "/european-readiness/":
            return verifier.Response(self.home, url, "text/html")
        if url.endswith(".pdf"):
            return verifier.Response(self.pdf, url, "application/pdf")
        return verifier.Response(self.page, url, "text/html")

    def run(self, **kwargs):
        return verifier.run_verification(ISSUE, ORIGIN, fetch=self.fetch, retry_delay=0,
                                         sleep=lambda _: None,
                                         now=lambda: datetime(2026, 12, 14, 14, 30, tzinfo=timezone.utc), **kwargs)


class PublicVerificationTests(unittest.TestCase):
    def assert_failure(self, site, code, **kwargs):
        result = site.run(**kwargs)
        self.assertEqual("failed", result["status"], result)
        self.assertEqual(code, result["error"]["code"], result)
        return result

    def test_real_pdf_complete_public_release_is_verified(self):
        site = Site()
        result = site.run(expected_sha256=site.entry["sha256"])
        self.assertEqual("verified", result["status"], result)
        self.assertTrue(result["verified"])
        self.assertEqual(2, result["pdf"]["pages_rendered"])
        self.assertEqual(site.entry["sha256"], result["pdf"]["sha256"])
        self.assertEqual(site.entry["sha256"], result["pdf_sha256"])
        self.assertEqual(result["pdf_url"], result["public_pdf_url"])
        self.assertEqual(4, len(site.calls))
        self.assertTrue(result["verified_by_deadline"])
        self.assertIn("first_archive_row", result["checks_passed"])

    def test_current_date_does_not_fall_back_to_old_latest(self):
        site = Site()
        site.manifest["editions"][0]["date"] = "2026-12-04"
        result = self.assert_failure(site, "expected_edition_missing", attempts=3)
        self.assertEqual(3, result["attempts"])
        self.assertEqual(3, len(site.calls))

    def test_duplicate_date_is_critical_without_retry(self):
        site = Site()
        site.manifest["editions"].append(deepcopy(site.entry))
        result = self.assert_failure(site, "duplicate_edition")
        self.assertEqual(1, result["attempts"])

    def test_snapshot_digest_is_preserved_for_pipeline_stage_verification(self):
        site = Site()
        site.entry["snapshot_sha256"] = "e" * 64
        result = site.run()
        self.assertEqual("verified", result["status"], result)
        self.assertEqual("e" * 64, result["snapshot_sha256"])
        site.entry["snapshot_sha256"] = "wrong"
        self.assert_failure(site, "invalid_snapshot_hash")

    def test_newer_manifest_entry_requires_explicit_archive_scope(self):
        site = Site()
        newer = deepcopy(site.entry)
        newer.update(date="2026-12-15", page="/european-readiness/2026-12-15/",
                     pdf="/european-readiness/editions/Europe_Readiness_Daily_2026-12-15.pdf")
        site.manifest["editions"].insert(0, newer)
        site.home = home_html(newer, archive_row(site.entry))
        self.assert_failure(site, "expected_edition_not_latest", attempts=1)
        result = site.run(historical=True)
        self.assertEqual("verified", result["status"], result)
        self.assertEqual("archived_edition", result["scope"])
        self.assertNotIn("latest_homepage_card", result["checks_passed"])

    def test_html_returned_at_pdf_url_is_rejected(self):
        site = Site()
        site.pdf = b"<html><title>404</title></html>"
        self.assert_failure(site, "not_pdf")

    def test_pdf_hash_mismatch_is_not_retried(self):
        site = Site()
        site.pdf = site.pdf.replace(b"Europe", b"Europx", 1) if b"Europe" in site.pdf else site.pdf[:-9] + b"x" + site.pdf[-8:]
        result = self.assert_failure(site, "pdf_hash_mismatch")
        self.assertEqual(1, result["attempts"])

    def test_independently_expected_digest_detects_wrong_manifest(self):
        site = Site()
        self.assert_failure(site, "unexpected_package_hash", expected_sha256="1" * 64)
        self.assertEqual(1, len(site.calls))

    def test_truncated_pdf_is_rejected_even_if_manifest_hash_agrees(self):
        body = make_pdf()[:-20]
        site = Site(pdf=body)
        self.assert_failure(site, "truncated_pdf")

    def test_pdf_byte_count_mismatch(self):
        site = Site()
        site.entry["bytes"] += 1
        self.assert_failure(site, "pdf_length_mismatch")

    def test_pdf_page_count_is_read_from_actual_file(self):
        site = Site(pdf=make_pdf(pages=3))
        self.assert_failure(site, "pdf_page_count_mismatch")

    def test_pdf_with_wrong_first_page_edition_date_fails(self):
        site = Site(pdf=make_pdf(edition="2026-12-13"))
        self.assert_failure(site, "pdf_edition_date_mismatch")

    def test_page_without_selectable_text_fails(self):
        site = Site(pdf=make_pdf(blank_last=True))
        self.assert_failure(site, "pdf_without_selectable_text")

    def test_pending_qa_is_not_a_public_release(self):
        site = Site()
        site.entry["status"] = "QA_PENDING"
        self.assert_failure(site, "release_not_approved")

    def test_explicit_false_certification_blocks(self):
        site = Site()
        site.entry["format_certified"] = False
        self.assert_failure(site, "release_not_approved")

    def test_unreconciled_population_fails(self):
        site = Site()
        site.entry["retained_records"] = 351
        self.assert_failure(site, "unreconciled_population")

    def test_unreconciled_preserved_identities_fail(self):
        site = Site()
        site.entry["historical_identities"] = 496
        self.assert_failure(site, "unreconciled_identities")

    def test_exact_60_date_window_required(self):
        site = Site()
        site.entry["window_start"] = "2026-10-15"
        self.assert_failure(site, "incorrect_reporting_window")

    def test_other_region_cannot_be_substituted(self):
        site = Site()
        site.entry["pdf"] = "/us-readiness/editions/US_Domestic_Readiness_Daily_2026-12-14_FULL.pdf"
        self.assert_failure(site, "noncanonical_path")

    def test_stale_latest_card_fails_even_if_archive_links_are_current(self):
        site = Site()
        site.home = site.home.replace(b'<section id="latest">', b'<section id="latest"><a href="/european-readiness/2026-12-13/">Previous</a>')
        self.assert_failure(site, "conflicting_latest_links")

    def test_stale_hero_latest_shortcut_fails(self):
        site = Site()
        site.home = site.home.replace(b'href="/european-readiness/2026-12-14/">Read the latest', b'href="/european-readiness/2026-12-13/">Read the latest')
        self.assert_failure(site, "stale_latest_shortcut", attempts=1)

    def test_archive_pdf_does_not_match_edition(self):
        site = Site()
        old_row = archive_row(site.entry)
        wrong_row = old_row.replace("Europe_Readiness_Daily_2026-12-14.pdf", "Europe_Readiness_Daily_2026-12-13.pdf")
        site.home = site.home.replace(old_row.encode(), wrong_row.encode())
        self.assert_failure(site, "archive_link_mismatch")

    def test_dated_pdf_viewer_must_match(self):
        site = Site()
        site.page = site.page.replace(b'<object data="/european-readiness/editions/Europe_Readiness_Daily_2026-12-14.pdf', b'<object data="/european-readiness/editions/Europe_Readiness_Daily_2026-12-13.pdf')
        self.assert_failure(site, "pdf_viewer_mismatch")

    def test_visible_page_count_mismatch_fails(self):
        site = Site()
        site.page = site.page.replace(b"2-page", b"3-page")
        self.assert_failure(site, "page_count_metadata_mismatch", attempts=1)

    def test_limited_collection_needs_exact_public_disclosures(self):
        pdf = make_pdf()
        entry = make_entry(pdf)
        entry.update(status="limited-collection", collection_limitations=["Portugal water-sector source review incomplete."])
        site = Site(entry=entry, pdf=pdf)
        result = site.run()
        self.assertEqual("verified", result["status"], result)
        site.page = site.page.replace(b"Portugal water-sector source review incomplete.", b"")
        self.assert_failure(site, "collection_disclosure_missing")

    def test_limited_collection_without_disclosure_fails(self):
        site = Site()
        site.entry["status"] = "limited-collection"
        self.assert_failure(site, "missing_collection_disclosure")

    def test_transient_deployment_error_is_retried_same_package(self):
        site = Site()
        site.failures[ORIGIN + "/european-readiness/editions.json"] = [verifier.VerificationFailure("public_manifest", "http_503", "Temporarily unavailable", retryable=True)]
        result = site.run()
        self.assertEqual("verified", result["status"], result)
        self.assertEqual(2, result["attempts"])
        self.assertEqual("http_503", result["attempt_history"][0]["code"])
        self.assertNotIn("error", result)

    def test_transport_auth_failure_is_not_retried(self):
        site = Site()
        site.failures[ORIGIN + "/european-readiness/editions.json"] = verifier.VerificationFailure("public_manifest", "http_403", "Forbidden")
        result = self.assert_failure(site, "http_403")
        self.assertEqual(1, result["attempts"])

    def test_timezone_uses_both_est_and_edt(self):
        winter = datetime(2026, 12, 14, 14, 15, tzinfo=timezone.utc).astimezone(verifier.EASTERN)
        summer = datetime(2026, 7, 14, 13, 15, tzinfo=timezone.utc).astimezone(verifier.EASTERN)
        self.assertEqual((9, 15), (winter.hour, winter.minute))
        self.assertEqual((9, 15), (summer.hour, summer.minute))
        self.assertEqual("2026-12-13", datetime(2026, 12, 14, 2, tzinfo=timezone.utc).astimezone(verifier.EASTERN).date().isoformat())

    def test_cli_invalid_configuration_still_writes_failure_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "receipt.json"
            with patch("builtins.print"):
                code = verifier.main(["--expected-date", "2026-13-14", "--output", str(out)])
            self.assertEqual(1, code)
            self.assertEqual("invalid_date", json.loads(out.read_text())["error"]["code"])


if __name__ == "__main__":
    unittest.main()
