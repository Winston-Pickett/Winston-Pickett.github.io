#!/usr/bin/env python3
"""Persist truthful release outcomes; success requires the public verifier."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo


def persist_receipt(root: Path, relative: Path, payload: str):
    """Commit only the receipt on fresh remote main, never an unpushed release.

    A release push may have failed after creating a local publication commit.
    Reusing that checkout for a receipt push would unintentionally push both.
    """
    root = root.resolve()
    subprocess.run(['git', 'fetch', '--no-tags', '--depth=1', 'origin', 'main'], cwd=root, check=True, timeout=45)
    remote_head = subprocess.check_output(['git', 'rev-parse', 'FETCH_HEAD'], cwd=root, text=True).strip()
    with tempfile.TemporaryDirectory(prefix='europe-receipt-') as folder:
        checkout = Path(folder) / 'checkout'
        added = False
        try:
            subprocess.run(['git', 'worktree', 'add', '--detach', str(checkout), remote_head], cwd=root, check=True)
            added = True
            destination = checkout / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                if destination.read_text() == payload:
                    return
                raise ValueError('Release receipt already exists; preserve its original attempt')
            destination.write_text(payload, encoding='utf-8')
            subprocess.run(['git', 'add', '--', str(relative)], cwd=checkout, check=True)
            staged = subprocess.check_output(['git', 'diff', '--cached', '--name-only'], cwd=checkout, text=True).splitlines()
            if staged != [relative.as_posix()]:
                raise ValueError('Receipt persistence attempted to include another file')
            subprocess.run(['git', '-c', 'user.name=github-actions[bot]',
                            '-c', 'user.email=41898282+github-actions[bot]@users.noreply.github.com',
                            'commit', '-m', f'Record European release outcome {relative.parent.name}'], cwd=checkout, check=True)
            subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/main'], cwd=checkout, check=True, timeout=45)
        finally:
            if added:
                subprocess.run(['git', 'worktree', 'remove', '--force', str(checkout)], cwd=root, check=False)


def read_optional_json(path):
    if not path.exists():
        return None
    try:
        result = json.loads(path.read_text())
        return result if isinstance(result, dict) else None
    except (ValueError, OSError):
        return None


def bound_verification(verification, publication, edition, commit):
    if not verification or verification.get('verified') is not True:
        return False, None
    if not publication or not re.fullmatch(r'[0-9a-f]{40}', commit):
        return False, 'Public verification has no matching assembly receipt and committed publication SHA.'
    if verification.get('expected_date') != edition or publication.get('edition_date') != edition:
        return False, 'Public verification/assembly edition does not match this release attempt.'
    for name in ('pdf_sha256', 'snapshot_sha256'):
        expected = publication.get(name)
        if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected) or verification.get(name) != expected:
            return False, f'Public verification {name} does not match the assembled approved package.'
    scope = 'archived_edition' if publication.get('historical_only') else 'current_daily_release'
    if verification.get('scope') != scope or verification.get('status') != 'verified':
        return False, 'Public verification scope/status does not match this release attempt.'
    return True, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--edition', default='')
    parser.add_argument('--status', required=True)
    parser.add_argument('--commit', default='')
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--work-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    edition = args.edition or datetime.now(ZoneInfo('America/New_York')).date().isoformat()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', edition):
        raise ValueError('Invalid edition')
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    verification_path = args.work_dir / 'europe-public-verification.json'
    verification = read_optional_json(verification_path)
    publication = read_optional_json(args.work_dir / 'europe-publication.json')
    verified, binding_error = bound_verification(verification, publication, edition, args.commit)
    stages = [('edition_resolution', 'EXPECTED_OUTCOME'), ('package_validation', 'VALIDATION_OUTCOME'), ('publication_assembly','ASSEMBLY_OUTCOME'),
              ('repository_commit','COMMIT_OUTCOME'), ('committed_site_export','SITE_OUTCOME'),
              ('deployment_head_check','DEPLOY_HEAD_OUTCOME'), ('pages_deployment','DEPLOY_OUTCOME'),
              ('public_verification','VERIFY_OUTCOME')]
    failed = next((name for name, key in stages if os.environ.get(key) in {'failure','cancelled'}), None)
    if binding_error:
        failed = failed or 'public_verification_binding'
    if not verified and not failed:
        failed = 'runner_setup_or_missing_verification'
    details = ({'code': 'receipt_package_mismatch', 'message': binding_error} if binding_error else
               verification.get('error') if verification and not verified else None)
    if not details and not verified:
        details = read_optional_json(args.work_dir / 'europe-stage-error.json')
    validation_path = args.work_dir / 'europe-validation.json'
    if not details and not verified and failed == 'package_validation' and validation_path.exists():
        details = validation_path.read_text()[-5000:]
    if not details and not verified:
        details = {'stage': failed, 'message': 'Inspect the failed workflow step for its execution error. The approved package and recovery artifacts are preserved.'}
    result = {'schema_version':1, 'edition_date':edition, 'recorded_at':now,
              'status':'public_verified' if verified else 'critical_exception',
              'execution_status': args.status,
              'verified':verified, 'failed_stage':failed, 'details':details,
              'publication_commit':args.commit or None,
              'workflow_run':os.environ.get('GITHUB_RUN_ID'),
              'verified_by_deadline':verification.get('verified_by_deadline',False) if verified else False,
              'public_verification':verification,
              'recovery_instruction':None if verified else 'Preserve the last valid public edition. Retry the failed stage with the same approved package. Do not restart research or relabel an old edition.'}
    args.work_dir.mkdir(parents=True, exist_ok=True)
    outcome_path = args.work_dir / 'europe-release-outcome.json'
    outcome_path.write_text(json.dumps(result,indent=2)+'\n')
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(summary,'a') as f:
            f.write(f'## Europe Readiness {edition}\n\n')
            if verified:
                f.write('**Public edition verified.**\n\n')
                f.write(f"[Dated reader]({verification['dated_page_url']})\n\n")
                f.write(f"PDF SHA-256: `{verification['pdf_sha256']}`\n\n")
                f.write(f"Verified by 10:00 a.m. Eastern: {result['verified_by_deadline']}.\n")
            else:
                f.write(f'**Publication exception at {failed}.**\n\n')
                f.write('```json\n'+json.dumps(details,indent=2)+'\n```\n\n')
                f.write(result['recovery_instruction']+'\n')
    run = os.environ.get('GITHUB_RUN_ID')
    attempt = os.environ.get('GITHUB_RUN_ATTEMPT','1')
    if run and re.fullmatch(r'\d+',run) and re.fullmatch(r'\d+',attempt):
        relative = Path('european-readiness/production/cycles')/edition/f'{run}-{attempt}-release.json'
        try:
            persist_receipt(args.root, relative, json.dumps(result,indent=2)+'\n')
        except (subprocess.SubprocessError, OSError, ValueError):
            print('Receipt commit failed; exact receipt is retained as a workflow artifact. No force push attempted.',file=sys.stderr)
            if verified:
                return 2
    print(json.dumps(result,indent=2))
    return 0 if verified else 2


if __name__ == '__main__':
    sys.exit(main())
