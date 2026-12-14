# Europe Readiness Daily: automatic publication recovery

**Approved:** December 14, 2026, America/New_York  
**Scope:** Europe Readiness Daily only  
**Controlling editorial standard:** [Readiness V2 frozen standard](../readiness-standards/V2_FROZEN_STANDARD.md)  
**Public destination:** https://winston-pickett.github.io/european-readiness/

## Decision

Restore one validated European edition each calendar day, including weekends and holidays, with a verified public edition targeted by 10:00 a.m. Eastern. Use persistent research, an immutable editorial snapshot, independent build/QA/release checkpoints and retries of the failed stage. Preserve the frozen analytical and visual standard. This is an operational recovery amendment, not a redesign or a reduction in factual standards.

The recovery proposal supplied by the user originated in the U.S. workstream. Its Louisiana incident, US26 identities, December 10 baseline and U.S. verification workflow do not apply to Europe. European evidence, historical records, artwork, Russian force posture/NATO analysis and publication paths remain authoritative. The U.S. publication is outside this change.

## Confirmed starting point

At recovery inspection on December 14, the public European manifest and archive ended at December 4. December 5 through December 14 had not been published. The December 11-14 working checkpoints and the December 4 validated master were recovered from their existing private storage. The December 14 R3 checkpoint preserved 497 historical identities: 182 incidents, 40 readiness records, 130 strategic records and 145 nonadditive identities. These are recovered checkpoint figures, not a claim that R3 already passed release.

Preserve original checkpoints and source review history. Make corrections in separately identified revisions. Recover missed issues only from their own dated evidence. A later reconstruction must state its actual recovery time and historical research cutoff; it must never imply that later research was performed before an earlier morning deadline. Do not create empty or invented backfill editions to make an archive appear complete.

## Daily Eastern schedule

| Time | Stage | Required record |
|---|---|---|
| 04:00 | Research begins | Accepted records, field-level evidence and changes persisted immediately |
| 07:15 | Editorial cutoff | Immutable snapshot, actual cutoff, version, hashes and reconciliation |
| 07:30 | Document production | Complete Word master, Word-exported PDF and private derivatives from that snapshot |
| 08:30 | Quality assurance | Hash-bound factual, arithmetic, map, navigation, parity and visual evidence |
| 09:00 | Automatic public release | One commit for PDF, dated page, latest/archive and manifest |
| 09:15 and 09:45 | Verification/recovery | Reuse exact approved package, retry deployment or failed verification |
| 10:00 | Deadline check | Verified public success or explicit exception naming the failed stage |

All times use the IANA timezone `America/New_York`, including daylight saving changes. They are operating targets, not guarantees of GitHub, scheduling or research-provider availability. The actual research cutoff and collection gaps must remain visible. A worker that finishes before 07:15 may submit an earlier actual cutoff; it must not claim to have researched through a future time.

## Release decisions

| Condition | Decision |
|---|---|
| Mandatory integrity checks pass and coverage is complete | Publish the approved edition |
| Mandatory integrity checks pass and supported collection is incomplete | Publish a clearly labeled **limited-collection** edition and list the exact unassessed scope |
| Critical integrity or material evidence defect remains | Block, preserve the last valid edition, save recovery artifacts and report the exact exception |

Critical defects include a corrupt or absent PDF, missing mandatory cumulative register, lost stable IDs, unreconciled counts, unsupported material claims, materially incorrect geography, failed Word/PDF content parity and an incomplete mandatory readable-page inspection. A minor visual variation is noncritical only when it does not impair legibility, meaning, navigation or the approved visual standard. A source-access failure is a collection condition, not proof of falsity; use the V2 source-recovery hierarchy and record the outcome.

Unassessed late incidents, unavailable optional sources and supplemental research go to a persistent exception queue. An unresolved potentially high-impact incident requires an explicit materiality decision. If it could change the executive assessment, it must be adequately verified for inclusion or block release until properly adjudicated. It cannot be silently omitted or hidden by a generic limited-collection label.

## Snapshot and continuity controls

The cumulative structured register is authoritative for record identities and analytical totals. Preserve original provenance, source/event/discovery/review dates, revision history, excluded and aged-off identities. Never reset the register or treat the reviewed subset as the entire retained population. Separate incident, readiness and strategic populations; both front matrices derive exclusively from the same eligible incident set. The reporting window contains the 60 calendar dates ending on the edition date.

Freeze content by recording the exact input hashes and accepted-record timestamps. New post-cutoff information is queued for the next edition. A material correction creates a new labeled snapshot and downstream artifacts; it never overwrites a frozen snapshot. A failed conversion resumes conversion. A failed deployment retries the approved release bytes. Neither starts another research cycle.

Keep explicit stage status for research, frozen inputs, built documents, QA approval, repository commit, deployment and public verification. Passing an early stage does not certify a later stage. An unattended publication workflow is successful only after the expected live dated page, manifest, landing/archive links and PDF bytes agree with the approved package.

## Execution boundary and private artifacts

ChatGPT performs research, synthesis, source adjudication, materiality judgment and required visual inspection using supported authenticated connections. GitHub Actions runs deterministic checkpoint validation, release assembly, commit, deployment and independent public verification. A scheduled chat is not a guaranteed machine-to-machine API.

The initial recovery path accepts a package that has already passed the full private Word/PDF/derivative release gate. It publishes only its approved PDF, public-source register, public QA evidence and release metadata. Complete and abbreviated Word files, private storage identifiers, credentials and recipient lists stay out of the public repository and public workflow artifacts.

Unattended Word production inside GitHub additionally requires authenticated access to the private approved template and current editorial handoff, plus a pinned rendering environment and successful repeatability/parity test. The chat's Google Drive connection cannot be assumed to be a GitHub credential. Do not describe this dependency as installed or operational merely because the public release workflow exists. Until it is verified, the existing authenticated editorial worker supplies the validated Word-derived package; no unvalidated fallback or substitute PDF generator is permitted.

Existing private storage and authorized delivery requirements continue with separate status. Failure to deliver a private derivative or an email cannot be described as success. Public release verification is also separate from those delivery channels. No new recipient or external messaging destination is authorized by this public document.

## Publication and fallback

Use `european-readiness/editions/Europe_Readiness_Daily_YYYY-MM-DD.pdf`, the matching dated reader page and `editions.json`. Update the existing European landing page latest card and first archive row without changing unrelated site sections. Preserve earlier dated files and revision history. An archive-only recovery must not replace a newer latest edition.

Publication commits made with `GITHUB_TOKEN` do not start another push-triggered Pages workflow. The release workflow must explicitly deploy the exact committed public package and verify its resulting public URLs. On a transient Pages failure, retry the same approved package. The existing December 4 or later validated public edition remains the fallback; it must not be relabeled as today's issue. Recovery artifacts and precise failure status remain available if deployment cannot be completed.

## Acceptance and monitoring

1. Recover preserved checkpoints with no lost historical IDs or verified changes.
2. Resolve the actual European candidate's critical defects and produce one approved current release.
3. Verify an arbitrary expected edition date independently; reject stale dates, missing pages, invalid PDFs, count mismatches and wrong hashes.
4. Demonstrate immutable cutoff snapshots, isolated retries and explicit exception disposition.
5. Demonstrate an automatic commit, Pages deployment and live checksum verification from the exact approved package.
6. Separately demonstrate unattended Word/PDF/derivative generation from an authenticated snapshot before claiming full production automation.
7. Observe seven consecutive daily cycles. Each must record either a verified release or a documented critical exception. Report missed publication deadlines explicitly, even when the underlying research task completed.

Targets are 100% mandatory reconciliation, 100% live URL/manifest/PDF hash verification, and zero unsupported material claims. Installation, testing, current release status and seven-cycle observations belong in `production/IMPLEMENTATION_STATUS.json`; this policy alone is not proof of operational success.

## References

- [V2 frozen standard](../readiness-standards/V2_FROZEN_STANDARD.md)
- [European operating specification](WORKFLOW.md)
- [European format specification](FORMAT_STANDARD.md)
- [GitHub timezone-aware schedules](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onschedule)
- [GitHub token trigger and Pages behavior](https://docs.github.com/en/actions/concepts/security/github_token)
