# Europe production checkpoint contract

The frozen V2 standard remains authoritative. These scripts implement arithmetic,
input continuity and release controls. They do not verify a developing incident,
certify a map or substitute for readable-size inspection.

## Inputs and paths

Keep a cumulative native register with all original record identities and audit
history. `eligibility` values `dated` and `overlap` are additive. All other values
remain nonadditive, with a documented disposition. `primary_register` is exactly
`Incident`, `Readiness` or `Strategic`. `count_contribution` must agree with
eligibility. The native December 2026 fields are accepted without reconstruction.

Each versioned research directory contains:

| Input | Contract |
|---|---|
| register | Complete cumulative native JSON, including excluded identities |
| previous_register | Previous cumulative checkpoint, JSON or `.json.gz` |
| editorial | The fixed editorial input used by document production |
| coverage | JSON with `status: complete` or `limited` and exact disclosures |
| exceptions | JSON array of individually triaged unresolved/resolved items |
| additional inputs | Optional map, source audit, artwork, or renderer-input files |

The snapshot stores repository-root-relative references, SHA-256 digests and byte
counts. It cannot reference a parent directory or an absolute path. A compressed
historical checkpoint is hashed as stored; its JSON is decompressed for ID-level
reconciliation. Never invent a timestamp missing from an old checkpoint.

## Coverage and exceptions

Example limited coverage input:

```json
{
  "status": "limited",
  "disclosures": [
    {
      "scope": "Named country and sector",
      "what_was_not_assessed": "The specific source, incident or interval not assessed",
      "reason": "Source inaccessible during the bounded review"
    }
  ]
}
```

An open or deferred exception needs `id`, `kind`, `status`, `materiality`,
`assessment`, `reviewer`, `disclosure` and `next_action`. Permitted noncritical
kinds are `late_incident`, `optional_source`, `minor_visual` and
`supplementary_research`. A reviewer must explicitly triage materiality as
`not_material`. This triage does not certify the underlying incident. Unknown or
material impact blocks the release until adjudicated. Known corruption, count
defects, missing registers, unsupported material claims, parity failures, invalid
maps and material layout defects cannot be designated noncritical by changing a
materiality label. A resolved exception needs a resolution, reviewer and evidence.

```json
[
  {
    "id": "LATE-EXAMPLE",
    "kind": "late_incident",
    "status": "deferred",
    "materiality": "not_material",
    "assessment": "State the evidence supporting the materiality triage",
    "reviewer": "Identified reviewer",
    "disclosure": "State exactly what remains unassessed",
    "next_action": "Review in the next edition"
  }
]
```

Do not copy these illustrative assessments into a real report. Populate them with
the evidence actually assessed. The publisher must reproduce collection
disclosures in the public issue. Unfinished supplemental research requires the
limited-collection label; it cannot silently be represented as complete coverage.

## Freeze and audit

Run from the repository root:

```bash
python scripts/europe_readiness/checkpoint.py audit-register \
  --register path/to/register.json --previous path/to/previous.json.gz

python scripts/europe_readiness/checkpoint.py freeze \
  --register path/to/register.json --previous path/to/previous.json.gz \
  --editorial path/to/editorial.json --coverage path/to/coverage.json \
  --exceptions path/to/exceptions.json --edition YYYY-MM-DD \
  --input map=path/to/map.png --output path/to/snapshot.json

python scripts/europe_readiness/checkpoint.py validate \
  --snapshot path/to/snapshot.json
```

The normal snapshot uses the actual register cutoff, at or before 07:15 in
`America/New_York`, and is frozen on the edition's calendar date. New identities
in a normal scheduled snapshot require their actual `accepted_at` timestamp, no
later than the cutoff. Entries accepted later stay in the next edition's queue.
The validator does not infer event time from publication, discovery or retrieval.
Overlap evidence remains explicit and is excluded from new-onset IDs.

Use `--kind recovery --recovery-note "..."` for historical recovery or a delayed
cutoff, and `--kind correction` for a separately recorded correction. The note
must state the real timing limitation. Neither path changes the original cutoff
or claims a contemporaneous morning publication. Existing snapshots can be
retried identically; changed inputs require a new versioned path.

Freeze computes the 18-sector severity matrix and 15-mechanism cause matrix from
eligible incidents only. It also preserves a bridge by stable ID: previous
population plus additions, less exclusions, equals the current population.
Readiness and strategic records remain separate. A missing old ID blocks freeze,
even when it would have aged off; age-off means a retained nonadditive identity.
Stale declared summaries and matrix cells also block freeze.

`validate` reports `release_status: not_evaluated`. Successful input validation
does not authorize publication.

## Private QA and public gate receipt

Private Word files remain outside the public repository. The QA file uses paths
relative to a private `--artifact-root`, and binds its exact snapshot and dataset
hashes. Mandatory artifacts are `master_docx`, `pdf`, and `abbreviated_docx`;
include `abbreviated_pdf` when available to independently verify that derivative's
rendered page count.

Every required check below needs all of these fields:

```json
{
  "status": "passed",
  "reviewer": "Identified reviewer or named deterministic check",
  "completed_at": "2026-12-14T23:00:00+00:00",
  "finding": "The specific result, including material limitations",
  "dataset_sha256": "exact register SHA-256",
  "artifact_sha256": {"master_docx": "...", "pdf": "...", "abbreviated_docx": "..."},
  "evidence": {"path": "relative/private-evidence.json", "sha256": "exact report SHA-256"}
}
```

The artifact hash map in each check must equal the complete top-level artifact
hash map, including any optional rendered derivative. Evidence files must exist,
be nonempty and match their digests. A boolean or the word `passed` alone cannot
satisfy the gate. The required check names are:

- `editorial_evidence`
- `record_reconciliation`
- `mandatory_content`
- `word_pdf_parity`
- `full_page_visual`
- `map_certification`
- `links_navigation`
- `file_integrity`
- `derivative_parity`

The `full_page_visual` check additionally contains `pdf_page_count`,
`pdf_pages_inspected`, `abbreviated_page_count`, and
`abbreviated_pages_inspected`. Each inspected list must cover every physical page
in order. Evidence should retain readable-size render hashes and the reviewer
finding, including actual map borders, labels, legend, scale, source-supported
markers and attribution. Do not populate this list without doing the inspection.

The gate independently checks DOCX ZIP CRCs and document XML. Using the pinned
PyMuPDF environment, it parses every PDF page, rejects encrypted/empty/repaired
files or pages without selectable text, and compares the physical page count to
the inspection. These mechanical checks supplement the editorial and visual
evidence. They do not certify the truth of an attestation.

```bash
python scripts/europe_readiness/checkpoint.py gate \
  --snapshot path/to/snapshot.json --qa private/qa.json \
  --artifact-root private --output private/release-gate.json
```

The exportable gate receipt contains hashes, arithmetic/inspection observations,
disclosures and `release_mode: normal | limited-collection | blocked`, without
private document paths. It binds `snapshot_sha256`, `dataset_sha256`, `qa_sha256`,
and every `artifact_sha256`. It is a hash-bound receipt, not a cryptographic
signature. The authenticated producer and repository handoff remain part of the
trust boundary. The receipt always says `public_verification: not_performed`:
public publication must be independently verified after deployment.

## Resumable stage receipts

The optional `record-stage` command writes append-only, hash-linked receipts for
`frozen`, `built`, `qa_passed`, `committed`, and `public_verified`. Give each
snapshot its own state directory. Failed stage attempts remain in the chain.
Retries may resume that stage using the exact built artifact hashes, without
repeating research. A passed stage cannot be replaced with different bytes.

```bash
python scripts/europe_readiness/checkpoint.py record-stage \
  --snapshot path/to/snapshot.json --state-dir path/to/checkpoints \
  --stage committed --status failed --evidence private/deploy-failure.json \
  --artifact-hashes private/artifact-hashes.json
```

Stage evidence includes `snapshot_sha256`. A passed frozen stage needs
`integrity_passed: true`; a passed build needs the matching artifact hash map;
a passed QA stage needs `release_approved: true`. A passed public-verification
stage needs `verified: true`, the actual `public_pdf_url`, and a matching
`pdf_sha256`. The separate public verifier checks live URLs and manifests. A
successful report-generation job or repository commit is never publication
success.

## Tests

```bash
python -m unittest discover -s scripts/europe_readiness -p 'test_checkpoint.py'
```

The fixtures are synthetic. Tests cover retention and count failures, exact date
boundaries, late acceptance, freeze immutability, limited/critical decisions,
stale QA and evidence, corrupt containers, incomplete visual inspection, and
retry/public-verification stage controls. They are not editorial certification.
