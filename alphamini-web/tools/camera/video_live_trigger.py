from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SDK_ROOT = PROJECT_ROOT / "sdk"
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

asyncio.set_event_loop(asyncio.new_event_loop())

from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool

PACKAGE = "com.ubt.mini.videolive"
ACTIVITY = PACKAGE + "/.Test2Activity"


def main() -> int:
    parser = argparse.ArgumentParser(description="Trigger Alpha Mini VideoLive /startavatar via the bundled Test2Activity.")
    parser.add_argument("--robot-id", required=True, help="Robot name suffix, e.g. 0291")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    # Test2Activity has a single Start button whose click handler calls:
    # Master.get()->SkillsProxy.call("/startavatar", ...).
    # Focus traversal + ENTER avoids hard-coding screen coordinates.
    command = (
        f"am start -W -n {ACTIVITY} >/dev/null 2>&1; "
        "sleep 1; input keyevent 61; input keyevent 66; sleep 2"
    )

    MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
    Tool.run_py_pkg(command, robot_id=args.robot_id, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
