"""Read-only model and operational readiness check for a scheduled runner."""
from contextlib import contextmanager
import json

from backend.bi_readiness import check
from backend.database import read_only_connection


def main():
    with contextmanager(read_only_connection)() as db:
        data = check(db)
    print(json.dumps(data,default=str,indent=2))
    return 1 if data['checks'] and any(data['checks'][name] for name in
                                      ('invalid_item_arrays','invalid_totals','invalid_status')) else 0


if __name__=='__main__':
    raise SystemExit(main())
