"""Bounded standalone Node QA; stdin-based check_*.cjs are render helpers, not tests."""
from __future__ import annotations
import subprocess
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def main():
    files = sorted(p for p in (ROOT / 'tests').glob('test_*.cjs') if any(s in p.name for s in ('robot','chat','voice','visual')))
    failed = []
    for file in files:
        try:
            result = subprocess.run(['node',str(file)],cwd=ROOT,input='',text=True,capture_output=True,timeout=15)
            status = 'PASS' if result.returncode == 0 else 'FAIL'
            print(f'{status} {file.name}',flush=True)
            if result.returncode:
                failed.append(file.name)
                print((result.stderr or result.stdout)[-1600:],flush=True)
        except subprocess.TimeoutExpired:
            failed.append(file.name)
            print(f'TIMEOUT {file.name}',flush=True)
    print(f'JS standalone: {len(files)-len(failed)}/{len(files)} PASS',flush=True)
    return 1 if failed else 0

if __name__ == '__main__':
    raise SystemExit(main())
