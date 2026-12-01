from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-known-robot-restore.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Constants/lock.
if 'KNOWN_ROBOTS_PATH' not in s:
    s=s.replace('QUEUE_STATE_PATH = APP_ROOT / "runtime" / "fleet_action_queue.json"\n',
                'QUEUE_STATE_PATH = APP_ROOT / "runtime" / "fleet_action_queue.json"\nKNOWN_ROBOTS_PATH = APP_ROOT / "runtime" / "known_robots.json"\n_known_robots_lock = threading.Lock()\n',1)

# Helpers before connect_robot.
marker='def connect_robot(robot: dict[str, Any]) -> bool:\n'
if 'def _remember_robot' not in s:
    helper=r'''def _read_known_robots() -> list[dict[str, Any]]:
    if not KNOWN_ROBOTS_PATH.is_file():
        return []
    try:
        payload = json.loads(KNOWN_ROBOTS_PATH.read_text(encoding="utf-8"))
        items = payload.get("robots") if isinstance(payload, dict) else []
        return [dict(x) for x in (items or []) if isinstance(x, dict)]
    except Exception as exc:
        log.warning("Could not read known robots: %s", exc)
        return []


def _write_known_robots(items: list[dict[str, Any]]) -> None:
    try:
        KNOWN_ROBOTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = KNOWN_ROBOTS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({"schema": 1, "robots": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, KNOWN_ROBOTS_PATH)
    except Exception as exc:
        log.warning("Could not persist known robots: %s", exc)


def _remember_robot(robot: dict[str, Any], *, desired_connected: bool = True) -> None:
    address = str(robot.get("address") or robot.get("ip") or "").strip()
    if not address:
        return
    name = str(robot.get("name") or "Alpha Mini")[:100]
    row = {
        "name": name,
        "address": address,
        "port": 8800,
        "type": str(robot.get("type") or "")[:100],
        "server": str(robot.get("server") or "")[:100],
        "desired_connected": bool(desired_connected),
        "updated_at": time.time(),
    }
    with _known_robots_lock:
        items = _read_known_robots()
        # One physical robot should have one remembered target. A successful
        # connection with the same EDU name but a new DHCP address replaces
        # the stale address automatically.
        kept = []
        for item in items:
            same_address = str(item.get("address") or "") == address
            same_name = name and str(item.get("name") or "") == name
            if same_address or same_name:
                continue
            kept.append(item)
        kept.append(row)
        _write_known_robots(kept[-32:])


def _restore_known_robots() -> None:
    now = time.time()
    restored = 0
    with _known_robots_lock:
        items = _read_known_robots()
    with _state_lock:
        for item in items:
            if not bool(item.get("desired_connected", True)):
                continue
            address = str(item.get("address") or "").strip()
            if not address:
                continue
            name = str(item.get("name") or "Alpha Mini")[:100]
            rid = _robot_id(name, address, 8800)
            existing = robots.get(rid, {})
            robots[rid] = {
                **existing,
                "robot_id": rid,
                "name": name,
                "address": address,
                "ip": address,
                "port": 8800,
                "type": str(item.get("type") or "")[:100],
                "server": str(item.get("server") or "")[:100],
                "alpha_mini": True,
                "model": "Alpha Mini",
                "discovery": "remembered",
                "discovery_method": list(dict.fromkeys([*(existing.get("discovery_method") or []), "remembered"])),
                "connected": False,
                "online": False,
                "status": "lost",
                "health_state": "RECONNECTING",
                "desired_connected": True,
                "next_reconnect_at": now + 0.25,
                "last_health_at": now,
            }
            restored += 1
    if restored:
        log.info("Restored %s remembered Alpha Mini target(s)", restored)
        _publish_event("robots")


'''
    if marker not in s: raise SystemExit('connect_robot marker not found')
    s=s.replace(marker,helper+marker,1)

# Remember successful connections.
needle='''    if ok:\n        global _last_device\n        _last_device = {"name": name, "address": address, "port": 8800}\n'''
repl='''    if ok:\n        _remember_robot({**robot, "name": name, "address": address, "ip": address}, desired_connected=True)\n        global _last_device\n        _last_device = {"name": name, "address": address, "port": 8800}\n'''
if needle not in s: raise SystemExit('connect success marker not found')
s=s.replace(needle,repl,1)

# Explicit disconnect persists user intent so next restart does not reconnect it.
needle='''def disconnect_robot(robot_id: str) -> bool:\n    _assistant_stop(robot_id, wait=False)\n    slot = _slot_for_robot(robot_id)\n'''
repl='''def disconnect_robot(robot_id: str) -> bool:\n    _assistant_stop(robot_id, wait=False)\n    with _state_lock:\n        remembered = dict(robots.get(robot_id) or {})\n    if remembered:\n        _remember_robot(remembered, desired_connected=False)\n    slot = _slot_for_robot(robot_id)\n'''
if needle not in s: raise SystemExit('disconnect marker not found')
s=s.replace(needle,repl,1)

# Restore before heartbeat threads start.
needle='''def main() -> None:\n    _patch_alphamini_websocket_compat()\n    threading.Thread(target=heartbeat_loop, daemon=True, name="alpha-mini-heartbeat").start()\n'''
repl='''def main() -> None:\n    _patch_alphamini_websocket_compat()\n    _restore_known_robots()\n    threading.Thread(target=heartbeat_loop, daemon=True, name="alpha-mini-heartbeat").start()\n'''
if needle not in s: raise SystemExit('main marker not found')
s=s.replace(needle,repl,1)

p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
