"""Prevent receipt replay and accidental publication during failure handling."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_outcome


class ReleaseReceiptTests(unittest.TestCase):
    def setUp(self):
        self.edition = '2026-12-14'
        self.commit = 'a' * 40
        self.assembly = {'edition_date': self.edition, 'pdf_sha256': 'b' * 64,
                         'snapshot_sha256': 'c' * 64, 'historical_only': False}
        self.verification = {'expected_date': self.edition, 'verified': True, 'status': 'verified',
                             'pdf_sha256': 'b' * 64, 'snapshot_sha256': 'c' * 64,
                             'scope': 'current_daily_release', 'verified_by_deadline': False}

    def test_success_requires_exact_current_assembly_bindings(self):
        self.assertEqual((True, None), release_outcome.bound_verification(self.verification, self.assembly, self.edition, self.commit))
        wrong = deepcopy(self.verification)
        wrong['snapshot_sha256'] = 'd' * 64
        valid, reason = release_outcome.bound_verification(wrong, self.assembly, self.edition, self.commit)
        self.assertFalse(valid)
        self.assertIn('snapshot_sha256', reason)

    def test_success_without_a_publication_commit_is_rejected(self):
        valid, reason = release_outcome.bound_verification(self.verification, self.assembly, self.edition, '')
        self.assertFalse(valid)
        self.assertIn('committed publication SHA', reason)

    def test_historical_verification_cannot_claim_current_daily_release(self):
        receipt = deepcopy(self.verification)
        receipt['scope'] = 'archived_edition'
        self.assertFalse(release_outcome.bound_verification(receipt, self.assembly, self.edition, self.commit)[0])
        assembly = dict(self.assembly, historical_only=True)
        self.assertTrue(release_outcome.bound_verification(receipt, assembly, self.edition, self.commit)[0])

    def test_malformed_verification_still_emits_failure_outcome(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'europe-public-verification.json').write_text('{broken')
            with patch.dict(os.environ, {}, clear=True), patch('builtins.print'):
                status = release_outcome.main(['--edition', self.edition, '--status', 'failure', '--work-dir', str(path)])
            self.assertEqual(2, status)
            result = json.loads((path / 'europe-release-outcome.json').read_text())
            self.assertFalse(result['verified'])
            self.assertEqual('critical_exception', result['status'])

    def test_receipt_push_cannot_push_unpublished_local_release_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            remote, checkout = temp / 'remote.git', temp / 'checkout'
            def git(*args, cwd=None):
                return subprocess.check_output(['git', *args], cwd=cwd, text=True, stderr=subprocess.STDOUT).strip()
            git('init', '--bare', '--initial-branch=main', str(remote))
            git('init', '--initial-branch=main', str(checkout))
            git('config', 'user.name', 'Unit Test', cwd=checkout)
            git('config', 'user.email', 'test@example.invalid', cwd=checkout)
            (checkout / 'approved.txt').write_text('Already published baseline')
            git('add', 'approved.txt', cwd=checkout)
            git('commit', '-m', 'Existing public baseline', cwd=checkout)
            git('remote', 'add', 'origin', str(remote), cwd=checkout)
            git('push', '-u', 'origin', 'main', cwd=checkout)
            # Simulate a release commit whose first push failed.
            (checkout / 'unpublished-release.txt').write_text('Must not be pushed by failure notification')
            git('add', 'unpublished-release.txt', cwd=checkout)
            git('commit', '-m', 'Unpublished release', cwd=checkout)
            local_head = git('rev-parse', 'HEAD', cwd=checkout)
            relative = Path('european-readiness/production/cycles/2026-12-14/123-1-release.json')
            payload = '{"status":"critical_exception"}\n'
            release_outcome.persist_receipt(checkout, relative, payload)
            remote_files = git('--git-dir=' + str(remote), 'ls-tree', '-r', '--name-only', 'main').splitlines()
            self.assertIn(relative.as_posix(), remote_files)
            self.assertIn('approved.txt', remote_files)
            self.assertNotIn('unpublished-release.txt', remote_files)
            self.assertEqual(local_head, git('rev-parse', 'HEAD', cwd=checkout))
            remote_head = git('--git-dir=' + str(remote), 'rev-parse', 'main')
            # Replaying identical evidence is harmless; changing it is rejected.
            release_outcome.persist_receipt(checkout, relative, payload)
            self.assertEqual(remote_head, git('--git-dir=' + str(remote), 'rev-parse', 'main'))
            with self.assertRaisesRegex(ValueError, 'already exists'):
                release_outcome.persist_receipt(checkout, relative, '{"status":"changed"}\n')
            self.assertEqual(remote_head, git('--git-dir=' + str(remote), 'rev-parse', 'main'))


if __name__ == '__main__':
    unittest.main()
