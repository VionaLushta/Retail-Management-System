"""Isolated local launcher pinned to the Retail Studio development branch."""
import os
import sys
from unittest.mock import patch
from . import neon_runtime


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args in (['--help'], ['-h']):
        print('Retail Studio isolated Neon development: python -B -m backend.neon_development_local')
        return 0
    if args:
        print('NEON_DEVELOPMENT_ARGUMENTS_REJECTED')
        return 1
    try:
        # Do not inherit ambient libpq/Neon target overrides into the process.
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(('PG', 'API_PG', 'NEON_'))}
        clean.update(DB_ENV='neon_development', APP_ENV='development',
                     NEON_RUNTIME_PROFILE=neon_runtime.DEVELOPMENT_PROFILE)
        with patch.dict(os.environ, clean, clear=True):
            neon_runtime.activate(neon_runtime.DEVELOPMENT_PROFILE)
            from .account_database import account_connection
            with account_connection():
                pass
            from .main import app
            import uvicorn
            uvicorn.run(app, host='127.0.0.1', port=8000, proxy_headers=False,
                        access_log=False, workers=1, reload=False)
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        neon_runtime.report_failure('development_launcher', exc)
        print('NEON_DEVELOPMENT_START_FAILED')
        return 1
    finally:
        neon_runtime.clear_credentials()


if __name__ == '__main__':
    raise SystemExit(main())
