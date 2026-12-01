from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SDK_ROOT = PROJECT_ROOT / "sdk"
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

# pkg_tool expects a current event loop before it imports/uses SDK discovery.
asyncio.set_event_loop(asyncio.new_event_loop())

from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one Alpha Mini tool-shell command through port 8801.")
    parser.add_argument("--robot-id", required=True, help="Robot name suffix, e.g. 0291")
    parser.add_argument("--command", required=True)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
    Tool.run_py_pkg(args.command, robot_id=args.robot_id, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
