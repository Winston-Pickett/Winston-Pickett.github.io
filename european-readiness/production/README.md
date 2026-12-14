# European production handoff

Read [the approved recovery policy](../RECOVERY_PLAN.md), the [V2 standard](../../readiness-standards/V2_FROZEN_STANDARD.md) and [checkpoint contract](../../scripts/europe_readiness/CHECKPOINT_CONTRACT.md) first. The U.S. pipeline is separate.

## Current execution boundary

The authenticated editorial worker conducts research and builds the private Word master and derivatives. It exports the full PDF from Word and completes the mandatory editorial, map, parity and all-page review. GitHub Actions accepts only the resulting approved public package and performs deterministic validation, atomic publication, explicit Pages deployment and live verification.

This handoff uses existing supported connections. It does not assume that a Google Drive connection in ChatGPT is a GitHub credential. Fully unattended Word production inside GitHub remains a separate dependency until authenticated private-template access and a pinned renderer pass an end-to-end test. The 07:30 production handoff audit checks whether the external worker has already supplied a fully QA-approved package. A missing package is an explicit pending-production dependency, not proof of a content defect or a completed build. The worker can finish before the 08:30 QA audit and 09:00 release; the missing earlier checkpoint does not discard valid work. This job cannot generate the private Word documents itself.

## Research and immutable inputs

Keep each revision under `european-readiness/production/research/YYYY-MM-DD/rN/`. Save the native cumulative `register.json`, previous native register (optionally deterministic gzip), `editorial.json`, `coverage.json`, `exceptions.json` and supporting public-source evidence. Preserve all IDs, original narratives, source links and revision history. The native register stays authoritative for counts; never hand-edit a matrix to match a desired total.

Record real `accepted_at` timestamps on newly accepted records. The normal snapshot requires a same-day actual research cutoff no later than 07:15 Eastern. Earlier completion is disclosed with its actual cutoff. Late records go to the next edition's exception queue. A delayed recovery uses `--kind recovery` and an accurate disclosure; do not backdate acceptance times.

Run the checkpoint CLI from the repository root, using the actual revision paths:

```bash
python scripts/europe_readiness/checkpoint.py audit-register --register REGISTER --previous PREVIOUS
python scripts/europe_readiness/checkpoint.py freeze --root . --edition YYYY-MM-DD --register REGISTER --previous PREVIOUS --editorial EDITORIAL --coverage COVERAGE --exceptions EXCEPTIONS --output SNAPSHOT
python scripts/europe_readiness/checkpoint.py validate --root . --snapshot SNAPSHOT
```

`REGISTER`, `PREVIOUS` and other capitalized terms above denote the actual file paths, not literal filenames. Additional map/source/reconciliation inputs can be frozen using repeated `--input NAME=PATH`. The complete CLI is available with `--help`.

Submit a small candidate pointer at `candidates/YYYY-MM-DD.json` containing `edition_date`, `snapshot_path` relative to repository root and `snapshot_sha256`. The 07:15 job verifies this snapshot and records an immutable `frozen/YYYY-MM-DD.json` pointer. A changed snapshot cannot overwrite a passed freeze; use a new correction revision. If the scheduled freeze is missing, the 07:30 build or 08:30 QA audit can recover it only from the exact candidate matching the approved package, with a valid actual research cutoff and a separately recorded recovery time. This recovery never extends the 07:15 research cutoff or replaces an existing frozen pointer.

## Document and QA checkpoint

Use the approved private template and its existing native styles, original artwork and Word-first export. Derive all register appendices and matrices from the same frozen inputs. Persist the rendering environment version, exact source file hashes, image hashes and actual conversion result. Keep complete/abbreviated/LinkedIn Word artifacts private.

The QA attestation must bind the exact snapshot, register and private artifact hashes. Each mandatory check needs an identified reviewer, real completion time, substantive finding and a nonempty hashed evidence file. A list of booleans is insufficient. Include complete readable-page inspection ranges and actual PDF page count. Reviewers must actually perform the inspections they attest. Use the public-safe QA schema; artifact paths are local basenames, never private Drive IDs or access tokens.

```bash
python scripts/europe_readiness/checkpoint.py gate --root . --snapshot SNAPSHOT --qa QA --artifact-root PRIVATE_ARTIFACT_DIRECTORY --output GATE_RECEIPT
```

Do not stage a public package if this gate is blocked. Save the precise exception and resume the failed stage. An unresolved material claim cannot be recast as a harmless access exception.

## Public package and release

Create metadata with title, summary, actual `research_cutoff`, `publication_type` (`scheduled`, `recovery` or `correction`), detailed `collection_limitations`, and recovery disclosure when applicable. The publisher copies only the already-approved PDF and public-safe QA/evidence JSON. Its public validator checks the prior private-document hash bindings without pretending the private Word files are available in GitHub.

```bash
python scripts/europe_readiness/publish.py stage --root . --snapshot SNAPSHOT --gate-receipt GATE_RECEIPT --qa-attestation QA --pdf APPROVED_PDF --evidence-root EVIDENCE_DIRECTORY --metadata METADATA --package-dir european-readiness/production/packages/YYYY-MM-DD/REVISION --ready european-readiness/production/ready.json
python scripts/europe_readiness/publish.py validate --root . --ready european-readiness/production/ready.json --expected-date YYYY-MM-DD
```

An early-finishing worker can stage the package before the 07:15 job. Use `validate --preflight` for that early package-integrity check; it does not authorize publication. Default validation and every actual scheduled publication require the approved package to match the immutable frozen pointer. A missing pointer blocks release; an existing mismatched pointer also blocks preflight and cannot be overwritten.

Commit the immutable input files, approved package and ready pointer as one handoff. Normal release is scheduled for 09:00 Eastern. Recovery retries at 09:15 and 09:45 reuse the same approved bytes. Do not trigger publication by changing an old report's date or replacing the last valid PDF with an unapproved draft.

For an explicitly authorized immediate recovery, commit `recovery-request.json` with `kind: recovery` (or `correction`), `edition_date`, and the exact SHA-256 of `ready.json`. That commit triggers the automatic release workflow. It verifies the package, assembles the canonical PDF, dated reader, manifest and landing/archive update, commits them together, explicitly deploys Pages and verifies the expected live edition/hash. No separate manual GitHub upload is required after a valid handoff.

Private Word delivery and existing authorized messages remain separate responsibilities of the authenticated editorial worker. Preserve previous revisions, check for duplicate deliveries and report each actual outcome. Recipient details belong only in private task instructions.

## Failure, fallback and monitoring

An invalid package produces a failed release workflow and a precise stage exception. Checkpoint and release receipts persist under `cycles/YYYY-MM-DD/` and in workflow artifacts. They contain public operational metadata only. GitHub Actions notifications follow the account's existing notification settings; they are not proof that a notification was delivered.

The separate public verifier checks at 09:15, 09:45 and 10:00 Eastern and after Pages deployment. It requires the expected edition rather than accepting the previous latest issue. It rejects HTML returned as a PDF, wrong byte counts/hashes, missing page links, stale archive/manifest entries, invalid PDF content and mismatched collection disclosures.

```bash
python scripts/europe_readiness/verify_public.py --expected-date YYYY-MM-DD --expected-sha256 APPROVED_SHA256 --output RECEIPT
```

Use `--allow-historical` only for an explicitly identified archive verification. A historical success does not count as today's release. Record a current verified release or critical exception for seven consecutive scheduled cycles. The existing public edition remains the truthful fallback when a new release is blocked.
