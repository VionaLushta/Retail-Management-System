"""Dedicated local Neon API launcher; execution needs separate operator approval."""
import os
import sys
from unittest.mock import patch
from . import neon_runtime


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args in (['--help'],['-h']):
        print('Local Neon read-only API: python -B -m backend.neon_local (no credential arguments).')
        return 0
    if args:
        print('NEON_LOCAL_ARGUMENTS_REJECTED')
        return 1
    try:
        # Process-only sanitization; no .env or credential artifact is modified.
        clean = {k:v for k,v in os.environ.items() if not k.startswith(('PG','API_PG','NEON_'))}
        clean['DB_ENV'] = 'neon_development'
        with patch.dict(os.environ,clean,clear=True):
            neon_runtime.activate()
            from .main import app
            import uvicorn
            uvicorn.run(app,host='127.0.0.1',port=8000,proxy_headers=False,access_log=False,
                        workers=1,reload=False)
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        neon_runtime.report_failure('launcher', exc)
        print('NEON_LOCAL_START_FAILED')
        return 1
    finally:
        neon_runtime.clear_credentials()


if __name__ == '__main__':
    raise SystemExit(main())
