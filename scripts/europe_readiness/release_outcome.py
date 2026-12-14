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
from zoneinfo import ZoneInfo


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
    verification = json.loads(verification_path.read_text()) if verification_path.exists() else None
    verified = bool(verification and verification.get('verified') is True and verification.get('expected_date') == edition)
    stages = [('package_validation', 'VALIDATION_OUTCOME'), ('publication_assembly','ASSEMBLY_OUTCOME'),
              ('repository_commit','COMMIT_OUTCOME'), ('pages_deployment','DEPLOY_OUTCOME'),
              ('public_verification','VERIFY_OUTCOME')]
    failed = next((name for name, key in stages if os.environ.get(key) in {'failure','cancelled'}), None)
    if not verified and not failed:
        failed = 'runner_setup_or_missing_verification'
    details = verification.get('error') if verification and not verified else None
    validation_path = args.work_dir / 'europe-validation.json'
    if not details and not verified and validation_path.exists():
        details = validation_path.read_text()[-5000:]
    result = {'schema_version':1, 'edition_date':edition, 'recorded_at':now,
              'status':'public_verified' if verified else 'critical_exception',
              'verified':verified, 'failed_stage':failed, 'details':details,
              'publication_commit':args.commit or None,
              'workflow_run':os.environ.get('GITHUB_RUN_ID'),
              'verified_by_deadline':verification.get('verified_by_deadline',False) if verified else False,
              'public_verification':verification,
              'recovery_instruction':None if verified else 'Preserve the last valid public edition. Retry the failed stage with the same approved package. Do not restart research or relabel an old edition.'}
    args.work_dir.mkdir(parents=True, exist_ok=True)
    (args.work_dir / 'europe-release-outcome.json').write_text(json.dumps(result,indent=2)+'\n')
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
        destination = args.root/relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise ValueError('Release receipt already exists; preserve its original attempt')
        destination.write_text(json.dumps(result,indent=2)+'\n')
        try:
            subprocess.run(['git','config','user.name','github-actions[bot]'],cwd=args.root,check=True)
            subprocess.run(['git','config','user.email','41898282+github-actions[bot]@users.noreply.github.com'],cwd=args.root,check=True)
            subprocess.run(['git','add','--',str(relative)],cwd=args.root,check=True)
            subprocess.run(['git','commit','-m',f'Record European release outcome {edition}'],cwd=args.root,check=True)
            subprocess.run(['git','push','origin','HEAD:main'],cwd=args.root,check=True)
        except subprocess.CalledProcessError:
            print('Receipt commit failed; exact receipt is retained as a workflow artifact. No force push attempted.',file=sys.stderr)
            if verified:
                return 2
    print(json.dumps(result,indent=2))
    return 0 if verified else 2


if __name__ == '__main__':
    sys.exit(main())
