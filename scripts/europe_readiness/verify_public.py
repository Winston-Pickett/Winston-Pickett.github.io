#!/usr/bin/env python3
"""Independently verify one European edition from the public HTTPS site.

This is a transport and publication-integrity check. It does not replace the
editorial, complete visual-review, or Word/PDF parity release gates.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import date, datetime, time as clock_time, timedelta, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import ssl
import sys
import time
from typing import Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


PUBLIC_ORIGIN = "https://winston-pickett.github.io"
REGION_PATH = "/european-readiness/"
EASTERN = ZoneInfo("America/New_York")
PUBLICATION = "Europe Readiness Daily"
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_TEXT_BYTES = 8 * 1024 * 1024
RELEASE_STATUSES = {"final", "limited-collection", "limited_collection"}
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class VerificationFailure(Exception):
    def __init__(self, stage: str, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.stage = stage
        self.code = code
        self.retryable = retryable

    def as_dict(self) -> dict:
        return {"stage": self.stage, "code": self.code,
                "message": str(self), "retryable": self.retryable}


@dataclass
class Response:
    body: bytes
    url: str
    content_type: str = ""


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list = field(default_factory=list)

    def nodes(self) -> Iterator["Node"]:
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.nodes()

    def text(self) -> str:
        return " ".join(child.text() if isinstance(child, Node) else child
                        for child in self.children)


class Document(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, body: bytes, stage: str):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]
        try:
            self.feed(body.decode("utf-8-sig"))
            self.close()
        except (UnicodeError, ValueError) as exc:
            raise VerificationFailure(stage, "invalid_html", "Page is not valid UTF-8 HTML.") from exc
        if not any(n.tag == "html" for n in self.root.nodes()):
            raise VerificationFailure(stage, "invalid_html", "Response does not contain an HTML document.")

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict((key, value or "") for key, value in attrs))
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for pos in range(len(self.stack) - 1, 0, -1):
            if self.stack[pos].tag == tag:
                del self.stack[pos:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def normalized_url(value: str, base: str) -> str:
    parts = urlsplit(urljoin(base, value))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, "", ""))


def origin_only(value: str) -> str:
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.netloc or parts.username or parts.password
            or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise VerificationFailure("configuration", "invalid_base_url",
                                  "--base-url must be an HTTPS site origin without a path, query, or credentials.")
    return urlunsplit(("https", parts.netloc.lower(), "", "", ""))


def parse_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("Noncanonical date")
        return parsed
    except (ValueError, TypeError) as exc:
        raise VerificationFailure("configuration", "invalid_date",
                                  "Expected edition date must have the form YYYY-MM-DD.") from exc


def https_get(url: str, *, timeout: float, limit: int, stage: str) -> Response:
    request = Request(url, headers={
        "User-Agent": "EuropeReadinessPublicVerification/1.0",
        "Cache-Control": "no-cache", "Pragma": "no-cache",
        "Accept": "application/pdf, application/json, text/html;q=0.9, */*;q=0.1",
    })
    try:
        with urlopen(request, timeout=timeout, context=ssl.create_default_context()) as reply:
            actual_url = reply.geturl()
            if normalized_url(actual_url, url) != normalized_url(url, url):
                raise VerificationFailure(stage, "unexpected_redirect",
                                          f"Canonical URL redirected to a different resource: {actual_url}")
            body = reply.read(limit + 1)
            if len(body) > limit:
                raise VerificationFailure(stage, "response_too_large", f"Response exceeds {limit} bytes.")
            return Response(body, actual_url, reply.headers.get("Content-Type", ""))
    except HTTPError as exc:
        # New files can be briefly unavailable while Pages deploys. Authentication
        # failures and other permanent client errors must not be blindly retried.
        retryable = exc.code in {404, 408, 425, 429, 500, 502, 503, 504}
        raise VerificationFailure(stage, f"http_{exc.code}",
                                  f"Public URL returned HTTP {exc.code}: {url}",
                                  retryable=retryable) from exc
    except (URLError, TimeoutError, ConnectionError, OSError) as exc:
        reason = str(getattr(exc, "reason", exc))
        tls_failure = isinstance(exc, ssl.SSLError) or isinstance(getattr(exc, "reason", None), ssl.SSLError)
        raise VerificationFailure(stage, "tls_error" if tls_failure else "network_error",
                                  f"Unable to retrieve {url}: {reason}",
                                  retryable=not tls_failure) from exc


def positive_integer(value, stage: str, field_name: str, *, allow_zero=False) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < (0 if allow_zero else 1):
        raise VerificationFailure(stage, "invalid_metadata", f"Manifest {field_name} must be a {'nonnegative' if allow_zero else 'positive'} integer.")
    return value


def validate_manifest(body: bytes, expected: date, origin: str,
                      expected_sha256: str | None, historical: bool) -> tuple[dict, list]:
    stage = "public_manifest"
    try:
        manifest = json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise VerificationFailure(stage, "invalid_json", "Public editions.json is not valid JSON.") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("editions"), list):
        raise VerificationFailure(stage, "invalid_schema", "Public manifest must contain an editions array.")
    if manifest.get("publication") != PUBLICATION:
        raise VerificationFailure(stage, "wrong_publication", "Manifest publication is not Europe Readiness Daily.")
    entries = manifest["editions"]
    matches = [e for e in entries if isinstance(e, dict) and e.get("date") == expected.isoformat()]
    if not matches:
        latest = entries[0].get("date") if entries and isinstance(entries[0], dict) else None
        raise VerificationFailure(stage, "expected_edition_missing",
                                  f"Expected {expected.isoformat()} is absent from the public manifest; listed latest is {latest}.",
                                  retryable=True)
    if len(matches) != 1:
        raise VerificationFailure(stage, "duplicate_edition", "Manifest contains more than one entry for the expected date.")
    entry = matches[0]
    if not historical and entry is not entries[0]:
        raise VerificationFailure(stage, "expected_edition_not_latest",
                                  "Expected edition is present but is not the first manifest entry.", retryable=True)
    if entry.get("status") not in RELEASE_STATUSES:
        raise VerificationFailure(stage, "release_not_approved",
                                  f"Edition status is {entry.get('status')!r}; expected final or limited-collection.")
    for key in ("format_certified", "critical_checks_passed"):
        if entry.get(key) is False:
            raise VerificationFailure(stage, "release_not_approved", f"Manifest explicitly reports {key}=false.")
    canonical_page = f"{origin}{REGION_PATH}{expected.isoformat()}/"
    canonical_pdf = f"{origin}{REGION_PATH}editions/Europe_Readiness_Daily_{expected.isoformat()}.pdf"
    for key, wanted in (("page", canonical_page), ("pdf", canonical_pdf)):
        value = entry.get(key)
        if not isinstance(value, str) or normalized_url(value, origin + "/") != wanted:
            raise VerificationFailure(stage, "noncanonical_path", f"Manifest {key} must point to {wanted}.")
    digest = entry.get("sha256", "")
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
        raise VerificationFailure(stage, "invalid_sha256", "Manifest needs a valid 64-character PDF SHA-256 digest.")
    if expected_sha256 and digest.lower() != expected_sha256.lower():
        raise VerificationFailure(stage, "unexpected_package_hash",
                                  "Public manifest digest differs from the independently expected package digest.")
    if "snapshot_sha256" in entry and (not isinstance(entry["snapshot_sha256"], str)
            or not SHA256_RE.fullmatch(entry["snapshot_sha256"])):
        raise VerificationFailure(stage, "invalid_snapshot_hash", "Manifest snapshot_sha256 must identify the frozen research snapshot with 64 hexadecimal characters.")
    positive_integer(entry.get("bytes"), stage, "bytes")
    positive_integer(entry.get("pages"), stage, "pages")
    if entry["bytes"] > MAX_PDF_BYTES:
        raise VerificationFailure(stage, "pdf_size_limit", "Manifest PDF exceeds the verifier's 100 MiB limit.")
    for key in ("incident_records", "readiness_records", "strategic_records", "retained_records",
                "historical_identities", "nonadditive_records", "nonadditive_pending_records"):
        if key in entry:
            positive_integer(entry[key], stage, key, allow_zero=True)
    population_keys = ("incident_records", "readiness_records", "strategic_records")
    if all(key in entry for key in population_keys) and "retained_records" in entry:
        if sum(entry[key] for key in population_keys) != entry["retained_records"]:
            raise VerificationFailure(stage, "unreconciled_population", "Manifest incident, readiness and strategic counts do not sum to retained_records.")
    nonadditive = entry.get("nonadditive_records", entry.get("nonadditive_pending_records"))
    if nonadditive is not None and all(k in entry for k in ("retained_records", "historical_identities")):
        if entry["retained_records"] + nonadditive != entry["historical_identities"]:
            raise VerificationFailure(stage, "unreconciled_identities", "Manifest retained plus nonadditive records do not sum to historical identities.")
    if ("nonadditive_records" in entry and "nonadditive_pending_records" in entry
            and entry["nonadditive_records"] != entry["nonadditive_pending_records"]):
        raise VerificationFailure(stage, "conflicting_nonadditive_counts", "Manifest nonadditive count fields disagree.")
    for key, wanted in (("window_start", (expected - timedelta(days=59)).isoformat()),
                        ("window_end", expected.isoformat())):
        if key in entry and entry[key] != wanted:
            raise VerificationFailure(stage, "incorrect_reporting_window", f"Manifest {key} must be {wanted} for the frozen 60-day calendar.")
    if entry["status"] in {"limited-collection", "limited_collection"}:
        limitations = entry.get("collection_limitations")
        if not isinstance(limitations, list) or not limitations or any(not isinstance(x, str) or not x.strip() for x in limitations):
            raise VerificationFailure(stage, "missing_collection_disclosure", "Limited-collection status requires an explicit collection_limitations list.")
    return entry, entries


def links(node: Node, base: str) -> set[str]:
    return {normalized_url(n.attrs["href"], base) for n in node.nodes()
            if n.tag == "a" and "href" in n.attrs}


def has_class(node: Node, value: str) -> bool:
    return value in node.attrs.get("class", "").split()


def assert_page_count_text(node: Node, expected_pages: int, stage: str) -> None:
    text = " ".join(node.text().split())
    page_counts = {int(n.replace(",", "")) for n in re.findall(r"\b([0-9][0-9,]*)[ -]pages?\b", text, re.I)}
    if not page_counts or page_counts != {expected_pages}:
        raise VerificationFailure(stage, "page_count_metadata_mismatch",
                                  f"Visible page count is {sorted(page_counts)}; manifest says {expected_pages}.", retryable=True)


def validate_home(body: bytes, entry: dict, origin: str, historical: bool) -> None:
    stage = "public_homepage"
    doc = Document(body, stage)
    page_url = normalized_url(entry["page"], origin + "/")
    pdf_url = normalized_url(entry["pdf"], origin + "/")
    current = [n for n in doc.root.nodes() if n.attrs.get("id") == "latest"]
    if not historical:
        if len(current) != 1:
            raise VerificationFailure(stage, "latest_card_missing", "Homepage must have one identifiable latest-edition section.")
        latest_links = links(current[0], origin + REGION_PATH)
        if page_url not in latest_links or pdf_url not in latest_links:
            raise VerificationFailure(stage, "stale_latest_card", "Homepage latest-edition links do not match the expected dated page and PDF.", retryable=True)
        other_editions = {u for u in latest_links if re.search(r"/european-readiness/\d{4}-\d{2}-\d{2}/$", u)}
        if other_editions != {page_url}:
            raise VerificationFailure(stage, "conflicting_latest_links", "Latest-edition section links to more than one edition date.")
        assert_page_count_text(current[0], entry["pages"], stage)
        for node in doc.root.nodes():
            if node.tag == "a" and "latest edition" in " ".join(node.text().lower().split()):
                href = node.attrs.get("href", "")
                # A local section-navigation anchor is not the hero's edition link.
                if href and not href.startswith("#") and normalized_url(href, origin + REGION_PATH) != page_url:
                    raise VerificationFailure(stage, "stale_latest_shortcut", "A homepage 'latest edition' shortcut points to another edition.", retryable=True)
    tables = [n for n in doc.root.nodes() if n.tag == "table" and has_class(n, "er-archive")]
    if len(tables) != 1:
        raise VerificationFailure(stage, "archive_missing", "Homepage archive table is missing or ambiguous.")
    rows = [n for n in tables[0].nodes() if n.tag == "tr" and any(c.tag == "time" for c in n.nodes())]
    matching_rows = [row for row in rows if any(n.tag == "time" and n.attrs.get("datetime") == entry["date"] for n in row.nodes())]
    if len(matching_rows) != 1:
        raise VerificationFailure(stage, "archive_entry_missing_or_duplicate", "Expected edition must have one archive row.", retryable=not matching_rows)
    row = matching_rows[0]
    if not historical and (not rows or row is not rows[0]):
        raise VerificationFailure(stage, "stale_archive_order", "Expected edition is not the first archive row.", retryable=True)
    row_links = links(row, origin + REGION_PATH)
    if page_url not in row_links or pdf_url not in row_links:
        raise VerificationFailure(stage, "archive_link_mismatch", "Expected archive row does not link to its dated page and PDF.")
    assert_page_count_text(row, entry["pages"], stage)


def validate_dated_page(body: bytes, entry: dict, origin: str) -> None:
    stage = "public_dated_page"
    doc = Document(body, stage)
    page_url = normalized_url(entry["page"], origin + "/")
    pdf_url = normalized_url(entry["pdf"], origin + "/")
    canonicals = [normalized_url(n.attrs.get("href", ""), page_url) for n in doc.root.nodes()
                  if n.tag == "link" and "canonical" in n.attrs.get("rel", "").split()]
    if canonicals != [page_url]:
        raise VerificationFailure(stage, "dated_page_canonical_mismatch", "Dated page must declare its own canonical URL.")
    dates = {n.attrs["datetime"] for n in doc.root.nodes() if n.tag == "time" and "datetime" in n.attrs}
    if entry["date"] not in dates:
        raise VerificationFailure(stage, "dated_page_date_mismatch", "Dated page does not display the expected edition date.")
    if pdf_url not in links(doc.root, page_url):
        raise VerificationFailure(stage, "dated_page_pdf_link_missing", "Dated page does not link to the expected PDF.")
    embedded = {normalized_url(n.attrs.get("data", n.attrs.get("src", "")), page_url)
                for n in doc.root.nodes() if n.tag in {"object", "iframe", "embed"}}
    if pdf_url not in embedded:
        raise VerificationFailure(stage, "pdf_viewer_mismatch", "Dated page's PDF reader does not load the expected canonical PDF.")
    assert_page_count_text(doc.root, entry["pages"], stage)
    digests = {v.lower() for v in re.findall(r"\b[0-9a-fA-F]{64}\b", doc.root.text())}
    if digests and entry["sha256"].lower() not in digests:
        raise VerificationFailure(stage, "dated_page_hash_mismatch", "Dated page's published digest differs from the manifest.")
    if entry["status"] in {"limited-collection", "limited_collection"}:
        text = " ".join(doc.root.text().lower().replace("-", " ").split())
        if "limited collection" not in text:
            raise VerificationFailure(stage, "limited_label_missing", "Dated page does not visibly identify a limited-collection edition.")
        for limitation in entry["collection_limitations"]:
            if " ".join(limitation.lower().replace("-", " ").split()) not in text:
                raise VerificationFailure(stage, "collection_disclosure_missing", "A declared collection limitation is absent from the dated page.")


def validate_pdf(body: bytes, entry: dict) -> dict:
    stage = "public_pdf"
    if not body.startswith(b"%PDF-"):
        raise VerificationFailure(stage, "not_pdf", "Canonical PDF URL returned non-PDF bytes, possibly an HTML error page.")
    if len(body) != entry["bytes"]:
        raise VerificationFailure(stage, "pdf_length_mismatch", f"PDF has {len(body)} bytes; manifest says {entry['bytes']}.")
    digest = hashlib.sha256(body).hexdigest()
    if digest != entry["sha256"].lower():
        raise VerificationFailure(stage, "pdf_hash_mismatch", "Public PDF SHA-256 does not match the approved manifest.")
    if b"%%EOF" not in body[-2048:]:
        raise VerificationFailure(stage, "truncated_pdf", "PDF trailer is missing its end-of-file marker.")
    try:
        import pymupdf
    except ImportError as exc:
        raise VerificationFailure("verifier_environment", "missing_pdf_parser", "Install the pinned PyMuPDF dependency before verifying a release.") from exc
    try:
        with pymupdf.open(stream=body, filetype="pdf") as pdf:
            if pdf.needs_pass or pdf.is_encrypted:
                raise VerificationFailure(stage, "encrypted_pdf", "Public PDF requires a password.")
            if pdf.is_repaired:
                raise VerificationFailure(stage, "repaired_pdf", "PDF parser had to repair the public file.")
            if len(pdf) != entry["pages"]:
                raise VerificationFailure(stage, "pdf_page_count_mismatch", f"PDF has {len(pdf)} pages; manifest says {entry['pages']}.")
            first_page = " ".join(pdf[0].get_text().split())
            expected = date.fromisoformat(entry["date"])
            forms = (expected.isoformat(), expected.strftime("%B ") + str(expected.day) + expected.strftime(", %Y"),
                     str(expected.day) + expected.strftime(" %B %Y"))
            if not any(form in first_page for form in forms):
                raise VerificationFailure(stage, "pdf_edition_date_mismatch", "First PDF page does not display the expected edition date.")
            rendered = 0
            text_characters = 0
            for page_number, page in enumerate(pdf, 1):
                text = page.get_text()
                if not text.strip():
                    raise VerificationFailure(stage, "pdf_without_selectable_text", f"PDF page {page_number} has no selectable text.")
                text_characters += len(text)
                # This establishes renderability, not a human visual approval.
                pixmap = page.get_pixmap(dpi=36, alpha=False)
                if not pixmap.width or not pixmap.height:
                    raise VerificationFailure(stage, "pdf_page_not_renderable", f"PDF page {page_number} failed to render.")
                rendered += 1
            return {"sha256": digest, "bytes": len(body), "pages": len(pdf),
                    "pages_rendered": rendered, "selectable_text_characters": text_characters,
                    "parser": "PyMuPDF", "parser_version": pymupdf.VersionBind}
    except VerificationFailure:
        raise
    except Exception as exc:
        raise VerificationFailure(stage, "invalid_pdf", f"Public PDF could not be fully parsed and rendered: {exc}") from exc


def verify_once(expected: date, origin: str, *, expected_sha256: str | None = None,
                historical=False, timeout=20.0, fetch: Callable = https_get,
                pdf_inspector: Callable = validate_pdf) -> dict:
    manifest_url = origin + REGION_PATH + "editions.json"
    manifest_response = fetch(manifest_url, timeout=timeout, limit=MAX_TEXT_BYTES, stage="public_manifest")
    entry, _ = validate_manifest(manifest_response.body, expected, origin, expected_sha256, historical)
    homepage_url = origin + REGION_PATH
    page_url = normalized_url(entry["page"], origin + "/")
    pdf_url = normalized_url(entry["pdf"], origin + "/")
    home = fetch(homepage_url, timeout=timeout, limit=MAX_TEXT_BYTES, stage="public_homepage")
    validate_home(home.body, entry, origin, historical)
    dated = fetch(page_url, timeout=timeout, limit=MAX_TEXT_BYTES, stage="public_dated_page")
    validate_dated_page(dated.body, entry, origin)
    pdf = fetch(pdf_url, timeout=timeout, limit=MAX_PDF_BYTES, stage="public_pdf")
    pdf_result = pdf_inspector(pdf.body, entry)
    return {"manifest_url": manifest_url, "manifest_sha256": hashlib.sha256(manifest_response.body).hexdigest(),
            "homepage_url": homepage_url, "dated_page_url": page_url, "pdf_url": pdf_url,
            "public_pdf_url": pdf_url, "pdf_sha256": pdf_result["sha256"],
            "snapshot_sha256": entry.get("snapshot_sha256"),
            "release_status": entry["status"], "research_cutoff": entry.get("research_cutoff"),
            "pdf": pdf_result,
            "checks_passed": ["live_expected_manifest", "manifest_metadata", "live_dated_page",
                              "archive_links", "pdf_sha256", "pdf_length", "pdf_page_count",
                              "pdf_edition_date", "selectable_text", "all_pages_renderable"]
                             + ([] if historical else ["latest_manifest_entry", "latest_homepage_card", "first_archive_row"])}


def run_verification(expected: date, origin: str, *, expected_sha256=None, historical=False,
                     attempts=4, retry_delay=10.0, timeout=20.0,
                     fetch: Callable = https_get, pdf_inspector: Callable = validate_pdf,
                     sleep: Callable = time.sleep, now: Callable = lambda: datetime.now(timezone.utc)) -> dict:
    record = {"schema_version": 1, "publication": PUBLICATION,
              "expected_date": expected.isoformat(),
              "scope": "archived_edition" if historical else "current_daily_release",
              "status": "failed", "verified": False, "attempt_history": [],
              "editorial_and_full_visual_certification": "separate_mandatory_release_gate"}
    for attempt in range(1, attempts + 1):
        try:
            result = verify_once(expected, origin, expected_sha256=expected_sha256,
                                 historical=historical, timeout=timeout, fetch=fetch,
                                 pdf_inspector=pdf_inspector)
            record.update(result)
            record["status"] = "verified"
            record["verified"] = True
            record["attempts"] = attempt
            break
        except VerificationFailure as failure:
            record["attempt_history"].append({"attempt": attempt, **failure.as_dict()})
            record["error"] = failure.as_dict()
            record["attempts"] = attempt
            if not failure.retryable or attempt == attempts:
                break
            sleep(retry_delay)
    checked_at = now().astimezone(timezone.utc)
    deadline = datetime.combine(expected, clock_time(10, 0), EASTERN)
    record["checked_at_utc"] = checked_at.isoformat()
    record["checked_at_eastern"] = checked_at.astimezone(EASTERN).isoformat()
    record["deadline_eastern"] = deadline.isoformat()
    record["verified_by_deadline"] = record["status"] == "verified" and checked_at <= deadline
    if record["status"] == "verified":
        record.pop("error", None)
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-date", default=datetime.now(EASTERN).date().isoformat())
    parser.add_argument("--expected-sha256", help="Independently approved PDF digest; optional for legacy editions.")
    parser.add_argument("--base-url", default=PUBLIC_ORIGIN, help="HTTPS site origin, without /european-readiness/.")
    parser.add_argument("--output", type=Path, default=Path("europe-public-verification.json"))
    parser.add_argument("--allow-historical", action="store_true", help="Verify an archive edition without claiming it is today's latest release.")
    parser.add_argument("--attempts", type=int, choices=range(1, 7), default=4)
    parser.add_argument("--retry-delay", type=float, default=10.0)
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args(argv)
    try:
        expected = parse_date(args.expected_date)
        origin = origin_only(args.base_url)
        if args.expected_sha256 and not SHA256_RE.fullmatch(args.expected_sha256):
            raise VerificationFailure("configuration", "invalid_expected_hash", "--expected-sha256 must be a 64-character hexadecimal digest.")
        if not 0 <= args.retry_delay <= 30 or not 1 <= args.timeout <= 30:
            raise VerificationFailure("configuration", "invalid_retry_bounds", "Retry delay must be 0-30 seconds; request timeout must be 1-30 seconds.")
        if expected > datetime.now(EASTERN).date():
            raise VerificationFailure("configuration", "future_edition", "A future edition cannot be verified as a public daily release.")
        record = run_verification(expected, origin, expected_sha256=args.expected_sha256,
                                  historical=args.allow_historical, attempts=args.attempts,
                                  retry_delay=args.retry_delay, timeout=args.timeout)
    except VerificationFailure as failure:
        record = {"schema_version": 1, "publication": PUBLICATION, "status": "failed", "verified": False,
                  "expected_date": args.expected_date, "attempts": 0, "error": failure.as_dict(),
                  "checked_at_utc": datetime.now(timezone.utc).isoformat()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2, ensure_ascii=False))
    return 0 if record["status"] == "verified" else 1


if __name__ == "__main__":
    sys.exit(main())
