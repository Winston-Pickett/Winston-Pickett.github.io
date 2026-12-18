"""Exercises gated publication, rollback, historical recovery and corrections."""
from copy import deepcopy
from datetime import date, timedelta
import io
import json
import re
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import checkpoint as core
import publish
import verify_public

SOURCE_ROOT = Path(__file__).resolve().parents[3]
HOME = (SOURCE_ROOT / 'european-readiness/index.html').read_text()
PAGE = (SOURCE_ROOT / 'european-readiness/2026-12-04/index.html').read_text()
OLD_ENTRY = next(entry for entry in json.loads((SOURCE_ROOT / 'european-readiness/editions.json').read_text())['editions']
                 if entry['date'] == '2026-12-04')


# The synthetic manifest starts with December 4 alone. Keep the matching
# archive row only, so newer live editions cannot outrank synthetic releases.
def fixture_archive(match):
    rows = re.findall(r'<tr.*?</tr>', match[2], re.S)
    prior = [row for row in rows if 'datetime="2026-12-04"' in row]
    if len(prior) != 1:
        raise ValueError("Expected one December 4 seed row")
    return match[1] + prior[0] + match[3]


HOME = re.sub(r'(<table class="er-archive"[^>]*>.*?<tbody>)(.*?)(</tbody>)',
              fixture_archive, HOME, count=1, flags=re.S)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + '\n')
    return path


def pdf_bytes(edition, omit=None):
    with pymupdf.open() as doc:
        for number in range(1, 3):
            page = doc.new_page()
            page.insert_text((40, 40), 'Europe Readiness Daily | ' + edition)
            for y, rid in enumerate(('EUR-INCIDENT-001', 'EUR-READINESS-001', 'EUR-STRATEGIC-001'), 1):
                if rid != omit:
                    page.insert_text((40, 60 + y * 20), rid + ': Test fixture record.')
            page.insert_text((40, 180), f'Page {number} of 2')
        return doc.tobytes()


def docx(path):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('word/document.xml', '<document><body><p>Unit test document, never a real publication.</p></body></document>')


def register(edition):
    rows = []
    for primary in core.REGISTERS:
        rows.append({'id': 'EUR-' + primary.upper() + '-001', 'primary_register': primary,
                     'eligibility': 'dated', 'count_contribution': 1, 'release_disposition': 'included',
                     'date': '2026-12-01', 'sector': core.SECTORS[0],
                     'release_sources': ['https://example.org/test-fixture'],
                     'event_date_basis': 'Unit fixture', 'release_finding': 'Unit fixture',
                     'mechanism': core.MECHANISMS[-1] if primary == 'Incident' else 'NA',
                     'cause_class': 'D2' if primary == 'Incident' else 'NA',
                     'severity': 'NR' if primary == 'Incident' else 'NA',
                     'severity_rationale': 'Synthetic fixture; never publish this data.'})
    return {'edition': edition, 'window_start': (date.fromisoformat(edition) - timedelta(days=59)).isoformat(),
            'cutoff': edition + 'T07:00:00-05:00', 'records': rows,
            'identity_count': 3, 'counts': {'Incident': 1, 'Readiness': 1, 'Strategic': 1}}


class PackageFixture:
    def __init__(self, root, private, edition='2026-12-14', revision='r1', kind='scheduled', limited=False, omit=None, freeze=True):
        self.root = root
        self.private = private / (edition + '-' + revision)
        self.private.mkdir()
        research = root / 'european-readiness/production/research' / edition / revision
        current = register(edition)
        previous = register((date.fromisoformat(edition) - timedelta(days=1)).isoformat())
        coverage = {'status': 'limited' if limited else 'complete', 'disclosures': []}
        if limited:
            coverage['disclosures'] = [{'scope': 'Portugal water sector', 'what_was_not_assessed': 'Operator updates after 06:45 were not checked.', 'reason': 'Official portal unavailable.'}]
        paths = {name: write_json(research / (name + '.json'), value) for name, value in {
            'register': current, 'previous_register': previous, 'editorial': {'fixture': True},
            'coverage': coverage, 'exceptions': []}.items()}
        recovery = 'Recovered from date-specific evidence during a later test; not a contemporaneous morning publication.' if kind != 'scheduled' else ''
        self.snapshot = research / 'snapshot.json'
        snapshot = core.make_snapshot(root, paths, edition, kind, recovery_note=recovery, created_at=edition + 'T12:05:00Z')
        core.immutable_json(self.snapshot, snapshot)
        self.frozen = root / 'european-readiness/production/frozen' / (edition + '.json')
        if kind == 'scheduled' and freeze:
            self.freeze()
        for name in ('master.docx', 'abbreviated.docx'):
            docx(self.private / name)
        self.pdf = self.private / 'report.pdf'
        self.pdf.write_bytes(pdf_bytes(edition, omit))
        (self.private / 'abbreviated.pdf').write_bytes(pdf_bytes(edition))
        evidence = write_json(self.private / 'review.json', {'fixture': True, 'finding': 'Synthetic verification evidence for tests only.'})
        artifact_names = {'master_docx': 'master.docx', 'pdf': 'report.pdf', 'abbreviated_docx': 'abbreviated.docx', 'abbreviated_pdf': 'abbreviated.pdf'}
        artifacts = {role: core.reference(self.private / name, self.private) for role, name in artifact_names.items()}
        hashes = {role: item['sha256'] for role, item in artifacts.items()}
        checks = {name: {'status': 'passed', 'reviewer': 'unit-test-only', 'finding': 'Synthetic gate fixture; not an editorial certification.',
                         'completed_at': edition + 'T12:10:00Z', 'dataset_sha256': snapshot['dataset_sha256'],
                         'artifact_sha256': hashes, 'evidence': core.reference(evidence, self.private)} for name in core.REQUIRED_CHECKS}
        checks['full_page_visual'].update(pdf_page_count=2, pdf_pages_inspected=[1, 2], abbreviated_page_count=2, abbreviated_pages_inspected=[1, 2])
        self.qa = write_json(self.private / 'qa.json', {'snapshot_sha256': core.file_sha(self.snapshot), 'dataset_sha256': snapshot['dataset_sha256'], 'artifacts': artifacts, 'checks': checks})
        receipt = core.release_gate(self.snapshot, root, self.qa, self.private)
        if not receipt['release_approved']:
            raise AssertionError(receipt)
        self.gate = write_json(self.private / 'gate.json', receipt)
        self.meta = write_json(self.private / 'metadata.json', {'summary': 'Synthetic publication used only in isolated unit-test temporary directories.'})
        self.package_dir = f'european-readiness/production/packages/{edition}/{revision}'
        self.ready = root / 'european-readiness/production' / ('ready-' + edition + '-' + revision + '.json')

    def freeze(self, **overrides):
        snapshot = core.load_json(self.snapshot)
        pointer = {'edition_date': snapshot['edition_date'], 'snapshot_path': self.snapshot.relative_to(self.root).as_posix(),
                   'snapshot_sha256': core.file_sha(self.snapshot), 'research_cutoff': snapshot['research_cutoff'],
                   'target_cutoff': snapshot['scheduled_cutoff'], 'frozen_at': snapshot['edition_date'] + 'T12:15:00Z'}
        return write_json(self.frozen, {**pointer, **overrides})

    def stage(self):
        args = type('Args', (), dict(root=self.root, package_dir=self.package_dir, snapshot=self.snapshot,
                                    gate_receipt=self.gate, qa_attestation=self.qa, pdf=self.pdf,
                                    evidence_root=self.private, metadata=self.meta, ready=self.ready))()
        return publish.stage(args)

    def replace_bound_json(self, role, change):
        ready = core.load_json(self.ready)
        package_path = self.root / ready['package_path']
        package = core.load_json(package_path)
        path = self.root / package[role]['path']
        data = core.load_json(path)
        change(data)
        write_json(path, data)
        package[role] = core.reference(path, self.root)
        write_json(package_path, package)
        ready['package_sha256'] = core.file_sha(package_path)
        write_json(self.ready, ready)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'repo'
        self.private = Path(self.temp.name) / 'private'
        self.private.mkdir()
        region = self.root / 'european-readiness'
        region.mkdir(parents=True)
        (region / 'index.html').write_text(HOME)
        write_json(region / 'editions.json', {'publication': 'Europe Readiness Daily', 'editions': [OLD_ENTRY]})
        dated = region / '2026-12-04/index.html'
        dated.parent.mkdir()
        dated.write_text(PAGE)
        old_pdf = region / 'editions/Europe_Readiness_Daily_2026-12-04.pdf'
        old_pdf.parent.mkdir()
        old_pdf.write_bytes(pdf_bytes('2026-12-04'))
        self.us = self.root / 'us-readiness/index.html'
        self.us.parent.mkdir()
        self.us.write_text('U.S. sentinel must remain untouched')

    def tearDown(self):
        self.temp.cleanup()

    def fixture(self, **kwargs):
        return PackageFixture(self.root, self.private, **kwargs)

    def test_valid_package_publishes_locally_and_passes_independent_verifier(self):
        f = self.fixture()
        f.stage()
        result = publish.publish(self.root, f.ready, '2026-12-14')
        self.assertEqual(4, len(result['changed_files']))
        self.assertEqual('not_performed', result['public_verification'])
        self.assertEqual('U.S. sentinel must remain untouched', self.us.read_text())
        self.assertEqual(PAGE, (self.root / 'european-readiness/2026-12-04/index.html').read_text())
        self.assertEqual(OLD_ENTRY, core.load_json(self.root / 'european-readiness/editions.json')['editions'][1])
        def get(url, **kwargs):
            from urllib.parse import urlsplit
            path = self.root / urlsplit(url).path.lstrip('/')
            return verify_public.Response((path / 'index.html' if path.is_dir() else path).read_bytes(), url)
        verified = verify_public.run_verification(date(2026, 12, 14), verify_public.PUBLIC_ORIGIN, fetch=get, attempts=1)
        self.assertTrue(verified['verified'], verified)
        self.assertEqual(result['snapshot_sha256'], verified['snapshot_sha256'])
        self.assertFalse(list((self.root / 'european-readiness/production/packages').rglob('*.docx')))

    def test_early_staging_is_preflight_only_until_exact_snapshot_is_frozen(self):
        f = self.fixture(freeze=False)
        result = f.stage()
        self.assertTrue(result['package_integrity_passed'])
        self.assertFalse(result['release_approved'])
        self.assertFalse(result['publication_ready'])
        self.assertEqual('unconfirmed', result['frozen_snapshot_status'])
        self.assertTrue(f.ready.exists())
        package_bytes = (self.root / f.package_dir / 'package.json').read_bytes()
        for operation in (publish.validate_ready, publish.publish):
            with self.assertRaisesRegex(ValueError, 'FROZEN_INPUT_MISSING'):
                operation(self.root, f.ready, '2026-12-14')
        self.assertEqual(HOME, (self.root / 'european-readiness/index.html').read_text())
        f.freeze()
        approved = publish.summary(publish.validate_ready(self.root, f.ready, '2026-12-14'))
        self.assertTrue(approved['publication_ready'])
        self.assertEqual('confirmed', approved['frozen_snapshot_status'])
        self.assertEqual(package_bytes, (self.root / f.package_dir / 'package.json').read_bytes())
        self.assertTrue(publish.publish(self.root, f.ready, '2026-12-14')['publication_ready'])

    def test_preflight_cli_does_not_authorize_missing_cutoff_pointer(self):
        f = self.fixture(freeze=False); f.stage()
        command = ['validate', '--root', str(self.root), '--ready', str(f.ready), '--expected-date', '2026-12-14']
        with patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(0, publish.main(command + ['--preflight']))
            self.assertFalse(json.loads(output.getvalue())['publication_ready'])
        with patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(2, publish.main(command))
            self.assertFalse(json.loads(output.getvalue())['publication_ready'])

    def test_preflight_still_rejects_corrupted_evidence_before_freeze(self):
        f = self.fixture(freeze=False); f.stage()
        write_json(self.root / f.package_dir / 'evidence/review.json', {'modified': True})
        with self.assertRaisesRegex(ValueError, 'evidence:'):
            publish.validate_ready(self.root, f.ready, preflight=True)

    def test_changed_frozen_pointer_blocks_release_and_preflight(self):
        f = self.fixture(); f.stage()
        original = core.load_json(f.frozen)
        alternate = f.snapshot.with_name('identical-snapshot.json')
        alternate.write_bytes(f.snapshot.read_bytes())
        cases = {'edition_date': '2026-12-13', 'snapshot_path': alternate.relative_to(self.root).as_posix(),
                 'snapshot_sha256': '0' * 64, 'research_cutoff': '2026-12-14T06:59:00-05:00',
                 'target_cutoff': '2026-12-14T07:14:00-05:00'}
        for key, value in cases.items():
            with self.subTest(field=key):
                write_json(f.frozen, {**original, key: value})
                for preflight in (False, True):
                    with self.assertRaisesRegex(ValueError, 'FROZEN_INPUT_MISMATCH'):
                        publish.validate_ready(self.root, f.ready, preflight=preflight)
                with self.assertRaisesRegex(ValueError, 'FROZEN_INPUT_MISMATCH'):
                    f.stage()
        self.assertEqual(HOME, (self.root / 'european-readiness/index.html').read_text())

    def test_invalid_freeze_timestamps_block_release(self):
        f = self.fixture(); f.stage()
        original = core.load_json(f.frozen)
        for stamp in (None, '', '2026-12-14T12:15:00', '2026-12-14T11:59:00Z',
                      '2026-12-14T12:14:59Z', '9999-12-14T12:15:00Z'):
            with self.subTest(frozen_at=stamp):
                write_json(f.frozen, {**original, 'frozen_at': stamp})
                with self.assertRaisesRegex(ValueError, 'FROZEN_INPUT_INVALID'):
                    publish.validate_ready(self.root, f.ready)
        write_json(f.frozen, {key: value for key, value in original.items() if key != 'frozen_at'})
        with self.assertRaisesRegex(ValueError, 'FROZEN_INPUT_INVALID'):
            publish.validate_ready(self.root, f.ready)

    def test_recovery_and_correction_keep_separate_explicit_release_path(self):
        for kind in ('recovery', 'correction'):
            with self.subTest(kind=kind):
                f = self.fixture(kind=kind, revision=kind, freeze=False)
                self.assertTrue(f.stage()['publication_ready'])
                self.assertFalse(f.frozen.exists())
                result = publish.summary(publish.validate_ready(self.root, f.ready))
                self.assertTrue(result['release_approved'])
                self.assertEqual('not_applicable', result['frozen_snapshot_status'])

    def test_retry_identical_package_makes_no_changes(self):
        f = self.fixture(); f.stage()
        publish.publish(self.root, f.ready, '2026-12-14')
        before = (self.root / 'european-readiness/editions.json').read_bytes()
        second = publish.publish(self.root, f.ready, '2026-12-14')
        self.assertTrue(second['idempotent'])
        self.assertTrue(second['is_latest'])
        self.assertFalse(second['historical_only'])
        self.assertEqual([], second['changed_files'])
        self.assertEqual(before, (self.root / 'european-readiness/editions.json').read_bytes())

    def test_identical_package_repairs_missing_delivery_files_without_new_revision(self):
        f = self.fixture(); f.stage()
        publish.publish(self.root, f.ready, '2026-12-14')
        path = self.root / 'european-readiness/2026-12-14/index.html'
        original = path.read_bytes()
        path.unlink()
        result = publish.publish(self.root, f.ready, '2026-12-14')
        self.assertEqual(['european-readiness/2026-12-14/index.html'], result['changed_files'])
        self.assertEqual(original, path.read_bytes())
        self.assertFalse((self.root / 'european-readiness/revisions').exists())

    def test_identical_package_repairs_balanced_but_wrong_manifest_counts(self):
        f = self.fixture(); f.stage()
        publish.publish(self.root, f.ready, '2026-12-14')
        path = self.root / 'european-readiness/editions.json'
        manifest = core.load_json(path)
        stamp = manifest['editions'][0]['prepared_for_release_at']
        manifest['editions'][0].update(incident_records=2, readiness_records=0)
        write_json(path, manifest)
        result = publish.publish(self.root, f.ready, '2026-12-14')
        self.assertFalse(result['idempotent'])
        corrected = core.load_json(path)['editions'][0]
        self.assertEqual((1, 1), (corrected['incident_records'], corrected['readiness_records']))
        self.assertEqual(stamp, corrected['prepared_for_release_at'])

    def test_ready_wrong_hash_blocks_before_writing_any_public_page(self):
        f = self.fixture(); f.stage()
        ready = core.load_json(f.ready); ready['package_sha256'] = '0' * 64; write_json(f.ready, ready)
        with self.assertRaisesRegex(ValueError, 'package SHA-256'):
            publish.publish(self.root, f.ready, '2026-12-14')
        self.assertEqual(HOME, (self.root / 'european-readiness/index.html').read_text())

    def test_failed_gate_cannot_be_staged(self):
        f = self.fixture()
        gate = core.load_json(f.gate); gate['release_approved'] = False; write_json(f.gate, gate)
        with self.assertRaisesRegex(ValueError, 'failed release gate'):
            f.stage()
        self.assertFalse(f.ready.exists())

    def test_pdf_modified_after_gate_fails(self):
        f = self.fixture(); f.stage()
        path = self.root / f.package_dir / 'payload.pdf'
        path.write_bytes(path.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, 'pdf:'):
            publish.validate_ready(self.root, f.ready)

    def test_stale_qa_digest_fails_even_if_packet_pointer_resealed(self):
        f = self.fixture(); f.stage()
        f.replace_bound_json('qa_attestation', lambda qa: qa['checks']['file_integrity'].update(finding='Changed review'))
        with self.assertRaisesRegex(ValueError, 'QA attestation digest mismatch'):
            publish.validate_ready(self.root, f.ready)

    def test_evidence_mutation_fails(self):
        f = self.fixture(); f.stage()
        write_json(self.root / f.package_dir / 'evidence/review.json', {'modified': True})
        with self.assertRaisesRegex(ValueError, 'evidence:'):
            publish.validate_ready(self.root, f.ready)

    def test_missing_register_id_in_pdf_blocks(self):
        f = self.fixture(omit='EUR-READINESS-001')
        with self.assertRaisesRegex(ValueError, 'omits preserved register identities'):
            f.stage()
        self.assertFalse(f.ready.exists())

    def test_private_path_or_file_locator_never_enters_public_package(self):
        f = self.fixture()
        meta = core.load_json(f.meta); meta['private_file_id'] = 'test-private-id'; write_json(f.meta, meta)
        with self.assertRaisesRegex(ValueError, 'private locator'):
            f.stage()
        self.assertFalse(f.ready.exists())

    def test_limited_collection_is_explicit_on_public_page_and_manifest(self):
        f = self.fixture(limited=True); f.stage()
        publish.publish(self.root, f.ready, '2026-12-14')
        entry = core.load_json(self.root / 'european-readiness/editions.json')['editions'][0]
        self.assertEqual('limited-collection', entry['status'])
        page = (self.root / 'european-readiness/2026-12-14/index.html').read_text()
        for item in entry['collection_limitations']:
            self.assertIn(item, page)
        self.assertIn('Limited-collection edition', page)

    def test_historical_recovery_does_not_replace_newer_latest(self):
        newest = self.fixture(); newest.stage(); publish.publish(self.root, newest.ready, '2026-12-14')
        before = (self.root / 'european-readiness/index.html').read_text()
        older = self.fixture(edition='2026-12-13', kind='recovery'); older.stage()
        result = publish.publish(self.root, older.ready, '2026-12-13')
        self.assertFalse(result['is_latest'])
        self.assertTrue(result['historical_only'])
        after = (self.root / 'european-readiness/index.html').read_text()
        self.assertEqual(before.split('<tbody>')[0], after.split('<tbody>')[0])
        self.assertEqual('2026-12-14', core.load_json(self.root / 'european-readiness/editions.json')['editions'][0]['date'])
        self.assertIn('Recovered from date-specific evidence', (self.root / 'european-readiness/2026-12-13/index.html').read_text())

    def test_same_day_change_requires_correction_and_preserves_prior_bytes(self):
        f = self.fixture(); f.stage(); publish.publish(self.root, f.ready, '2026-12-14')
        canonical = self.root / 'european-readiness/editions/Europe_Readiness_Daily_2026-12-14.pdf'
        original = canonical.read_bytes()
        invalid = self.fixture(revision='r2'); invalid.stage()
        with self.assertRaisesRegex(ValueError, 'explicitly labeled correction'):
            publish.publish(self.root, invalid.ready, '2026-12-14')
        correction = self.fixture(revision='r3', kind='correction'); correction.stage()
        result = publish.publish(self.root, correction.ready, '2026-12-14')
        revision_files = list((self.root / 'european-readiness/revisions/2026-12-14').rglob('*.pdf'))
        self.assertEqual(1, len(revision_files))
        self.assertEqual(original, revision_files[0].read_bytes())
        self.assertTrue(any('/revisions/' in path for path in result['changed_files']))
        archived = (revision_files[0].parent / 'index.html').read_text()
        self.assertIn('/european-readiness/revisions/', archived)
        self.assertNotIn('data="/european-readiness/editions/', archived)
        self.assertTrue((revision_files[0].parent / 'original-page.html').exists())

    def test_wrong_requested_date_blocks_stale_ready_pointer(self):
        f = self.fixture(); f.stage()
        with self.assertRaisesRegex(ValueError, 'differs from expected'):
            publish.validate_ready(self.root, f.ready, '2026-12-15')

    def test_local_transaction_rolls_back_on_interrupted_replace(self):
        f = self.fixture(); f.stage()
        old_home = (self.root / 'european-readiness/index.html').read_bytes()
        original_replace = publish.os.replace
        calls = 0
        def failing(source, destination):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise OSError('Simulated disk failure')
            return original_replace(source, destination)
        with patch.object(publish.os, 'replace', side_effect=failing):
            with self.assertRaisesRegex(OSError, 'Simulated disk failure'):
                publish.publish(self.root, f.ready, '2026-12-14')
        self.assertEqual(old_home, (self.root / 'european-readiness/index.html').read_bytes())
        self.assertFalse((self.root / 'european-readiness/2026-12-14/index.html').exists())
        self.assertFalse((self.root / 'european-readiness/editions/Europe_Readiness_Daily_2026-12-14.pdf').exists())


if __name__ == '__main__':
    unittest.main()
