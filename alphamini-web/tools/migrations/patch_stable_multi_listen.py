from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-stable-multi-listen.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
old='''def _robot_auto_listen(robot_id: str) -> bool:\n    rid = str(robot_id)\n    with _assistant_targets_lock:\n        values = _assistant_targets_load()\n        if rid in values:\n            return bool(values[rid])\n    with _assistant_config_lock:\n        return bool(_assistant_config.get("auto_listen", True))\n'''
new='''def _robot_auto_listen(robot_id: str) -> bool:\n    # Multi-robot invariant: a newly discovered robot must never open its\n    # microphone just because the global default is enabled. Only an explicit\n    # per-robot Start (persisted below) may opt a robot into auto-resume.\n    rid = str(robot_id)\n    with _assistant_targets_lock:\n        values = _assistant_targets_load()\n        return bool(values.get(rid, False))\n'''
if old not in s: raise SystemExit('robot auto listen block missing')
s=s.replace(old,new,1)

# Seed legacy remembered robot(s) once from the previous global auto_listen setting.
needle='''            robots[rid] = {\n                **existing,\n'''
repl='''            # Preserve the old single-robot behavior only for remembered units:\n            # if no explicit per-robot preference exists yet, migrate the legacy\n            # global auto_listen flag into this robot's durable target state.\n            with _assistant_targets_lock:\n                target_values = _assistant_targets_load()\n                if rid not in target_values:\n                    with _assistant_config_lock:\n                        legacy_auto_listen = bool(_assistant_config.get("auto_listen", True))\n                    target_values[rid] = legacy_auto_listen\n                    _assistant_targets_save()\n            robots[rid] = {\n                **existing,\n'''
# Ensure only restore-known occurrence gets replaced (first robots[rid] assignment after function start).
restore_pos=s.index('def _restore_known_robots()')
pos=s.find(needle,restore_pos)
if pos<0: raise SystemExit('restore assignment marker missing')
s=s[:pos]+s[pos:].replace(needle,repl,1)

# Stagger the first wake-ASR per worker to avoid a fleet-wide SDK burst.
old='''def _assistant_loop(robot_id: str, stop_event: threading.Event) -> None:\n    _assistant_update(robot_id, running=True, phase="waiting_wake", last_error=None)\n    try:\n        while not stop_event.is_set():\n            slot = _slot_for_robot(robot_id)\n            if slot is None:\n'''
new='''def _assistant_loop(robot_id: str, stop_event: threading.Event) -> None:\n    _assistant_update(robot_id, running=True, phase="waiting_wake", last_error=None)\n    startup_stagger_done = False\n    try:\n        while not stop_event.is_set():\n            slot = _slot_for_robot(robot_id)\n            if slot is None:\n'''
if old not in s: raise SystemExit('assistant loop header missing')
s=s.replace(old,new,1)
needle='''                if stop_event.wait(1.0):\n                    break\n                continue\n            with _assistant_config_lock:\n'''
repl='''                if stop_event.wait(1.0):\n                    break\n                continue\n            if not startup_stagger_done:\n                try:\n                    worker_offset = max(0, int(slot.get("port") or ALPHA_WORKER_POOL_START_PORT) - ALPHA_WORKER_POOL_START_PORT)\n                except (TypeError, ValueError):\n                    worker_offset = 0\n                stagger_seconds = min(3.75, worker_offset * 0.25)\n                startup_stagger_done = True\n                if stagger_seconds and stop_event.wait(stagger_seconds):\n                    break\n            with _assistant_config_lock:\n'''
# Find specifically inside assistant loop
loop_pos=s.index('def _assistant_loop(')
pos=s.find(needle,loop_pos)
if pos<0: raise SystemExit('assistant stagger insertion marker missing')
s=s[:pos]+s[pos:].replace(needle,repl,1)

p.write_text(s,encoding='utf-8')
print('PATCHED_STABLE_MULTI_LISTEN')
print('BACKUP',bak)
