"""Run ASR unit tests in their actual runtime; never require faster_whisper in the web venv."""
from __future__ import annotations
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASR_PYTHON = ROOT / '.runtime' / 'robot' / '.asr-venv' / 'Scripts' / 'python.exe'
TESTS = ('test_robot_asr_pcm_quality_v2.py', 'test_robot_mixed_asr_candidates_v1.py', 'test_robot_short_digits_asr_20261216.py', 'test_robot_vad_flow_20261229.py', 'test_asr_uncovered_frame_20261229.py')

def main():
    if not ASR_PYTHON.is_file():
        print(f'ASR environment not found: {ASR_PYTHON}', file=sys.stderr)
        return 2
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT) + os.pathsep + env.get('PYTHONPATH', '')
    command = [str(ASR_PYTHON), '-m', 'unittest', '-v', *(f'tests.{Path(name).stem}' for name in TESTS)]
    return subprocess.call(command, cwd=ROOT, env=env)

if __name__ == '__main__':
    raise SystemExit(main())
