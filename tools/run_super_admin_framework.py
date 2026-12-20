"""Run the Super Admin Playwright audit only through a disposable database lab."""
import argparse
import os
from shutil import copyfile
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--postgres-bin', required=True, type=Path)
    parser.add_argument('--edge', required=True, type=Path)
    parser.add_argument('--routes', help='Optional comma-separated route subset for a retest')
    parser.add_argument('--full-suite', action='store_true')
    args = parser.parse_args()
    if not (args.postgres_bin/'initdb.exe').is_file() or not args.edge.is_file():
        parser.error('Supply installed local PostgreSQL and Edge binaries.')
    env = dict(os.environ, RETAIL_SUPER_ADMIN_AUDIT='1', RETAIL_AUDIT_FRAMEWORK='1',
               RETAIL_AUDIT_BATCH='1', RETAIL_AUDIT_PYTHON=sys.executable, RETAIL_TEST_BROWSER=str(args.edge.resolve()))
    env.pop('RETAIL_AUDIT_FOCUS', None)
    if args.routes:
        env['RETAIL_AUDIT_FOCUS'] = args.routes
    evidence=ROOT/'local-artifacts'/'functional-audit'
    evidence.mkdir(parents=True,exist_ok=True)
    baseline=evidence/'super-admin-baseline-873.json'
    if not baseline.exists():
        copyfile(ROOT/'docs'/'SUPER_ADMIN_FUNCTIONAL_COVERAGE.json',baseline)
    command = [sys.executable, '-B', '-m', 'tools.verify_bi_staging',
               '--postgres-bin', str(args.postgres_bin.resolve()), '--profile', 'main', '--browser']
    if args.full_suite:
        command.append('--full-suite')
    framework_result=evidence/('super-admin-framework-retest.json' if args.routes else 'super-admin-framework.json')
    previous=framework_result.stat().st_mtime_ns if framework_result.exists() else None
    result = subprocess.run(command, cwd=ROOT, env=env, check=False)
    if not framework_result.exists() or framework_result.stat().st_mtime_ns==previous:
        print('No new Playwright evidence was produced. Existing reports were retained.', file=sys.stderr)
        return result.returncode or 1
    report = subprocess.run([sys.executable, '-B', '-m', 'tools.super_admin_coverage',
                             'local-artifacts/functional-audit', 'docs/SUPER_ADMIN_FUNCTIONAL_COVERAGE.json',
                             '--html', 'docs/SUPER_ADMIN_FUNCTIONAL_COVERAGE.html'], cwd=ROOT, check=False)
    return result.returncode or report.returncode


if __name__ == '__main__':
    raise SystemExit(main())
