"""Compatibility launcher: staging planning, SELECT only, no report-file writes.

Run python -B -m database.plan_full_import --dry-run. Optional --source verifies
the reference archive only. Backup/isolated procedures are in staging_import.py.
"""
try:
    from .full_import import main, run
except ImportError:
    from full_import import main, run


def build_plan(source=None):
    return run(source).report()


if __name__ == '__main__':
    raise SystemExit(main())
