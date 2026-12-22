"""Resolve audited filenames for an immutable, explicitly selected release profile."""
import argparse
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PR2 = '5dfe7f4a3b98d6d955029522c55bf18bebc7c4a8'
PR2_INVENTORY = (
    '007_product_inventory.sql','008_inventory_adjustment_history.sql',
    '009_inventory_operations.sql','010_store_operations.sql',
)
DATASET_ACTIVATION = '006_activate_illustrated_products.sql'


def plan(profile):
    for path in sorted((ROOT/'database/migrations').glob('*.sql')):
        if path.name == DATASET_ACTIVATION or (profile=='pr2' and path.name=='016_main_inventory_ledger.sql'):
            continue
        if path.name == PR2_INVENTORY[0] and profile == 'pr2':
            for name in PR2_INVENTORY:
                source = f'{PR2}:database/migrations/{name}'
                yield source, subprocess.check_output(['git','show',source],cwd=ROOT).replace(b'\r\n',b'\n')
        else:
            yield path.relative_to(ROOT).as_posix(),path.read_bytes().replace(b'\r\n',b'\n')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',required=True,choices=('main','pr2'))
    args=parser.parse_args()
    for index,(name,contents) in enumerate(plan(args.profile),1):
        print(f'{index:02d} {hashlib.sha256(contents).hexdigest()} {name}')
