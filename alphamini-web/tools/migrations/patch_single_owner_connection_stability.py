from pathlib import Path
import shutil

p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-single-owner-stability.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# 1) Stable physical identity: name is presentation data, IP:SDK-port is identity.
old='''def _robot_id(name: str, address: str, port: int) -> str:\n    identity = f"{name}|{address}|{port}"\n    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"alpha-mini:{identity}"))\n'''
new='''def _robot_id(name: str, address: str, port: int) -> str:\n    # Firmware can report truncated/changing names ("A", "Alp", "Alpha Mini").\n    # Using the name in identity creates duplicate logical robots for one IP,\n    # which can make two SDK workers fight over the same physical WebSocket.\n    canonical_address = str(address or "").strip().lower()\n    canonical_port = int(port or 8800)\n    identity = f"{canonical_address}|{canonical_port}"\n    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"alpha-mini:{identity}"))\n'''
if old not in s: raise SystemExit('robot_id block not found')
s=s.replace(old,new,1)

# 2) Per-address connect serialization.
anchor='_reconnect_inflight: set[str] = set()\n'
if '_connect_address_locks' not in s:
    add='''_connect_address_locks_guard = threading.RLock()\n_connect_address_locks: dict[str, threading.RLock] = {}\n\n\ndef _connect_lock_for_address(address: str) -> threading.RLock:\n    key = str(address or "").strip().lower()\n    with _connect_address_locks_guard:\n        lock = _connect_address_locks.get(key)\n        if lock is None:\n            lock = threading.RLock()\n            _connect_address_locks[key] = lock\n        return lock\n'''
    if anchor not in s: raise SystemExit('reconnect globals anchor not found')
    s=s.replace(anchor,anchor+add,1)

# Wrap connect_robot and rename existing implementation.
old_sig='def connect_robot(robot: dict[str, Any]) -> bool:\n'
if 'def _connect_robot_locked(' not in s:
    if old_sig not in s: raise SystemExit('connect_robot signature not found')
    wrapper='''def connect_robot(robot: dict[str, Any]) -> bool:\n    address = str(robot.get("address") or robot.get("ip") or "").strip()\n    if not address:\n        return False\n    with _connect_lock_for_address(address):\n        return _connect_robot_locked(robot)\n\n\ndef _connect_robot_locked(robot: dict[str, Any]) -> bool:\n'''
    s=s.replace(old_sig,wrapper,1)

# Canonical rid always comes from physical endpoint; merge any stale name-based row.
old='''    name = str(robot.get("name") or "Alpha Mini")[:100]\n    rid = str(robot.get("robot_id") or _robot_id(name, address, 8800))\n    payload = {\n'''
new='''    name = str(robot.get("name") or "Alpha Mini")[:100]\n    source_rid = str(robot.get("robot_id") or "").strip()\n    rid = _robot_id(name, address, 8800)\n    if source_rid and source_rid != rid:\n        with _state_lock:\n            stale = robots.pop(source_rid, None)\n            if stale:\n                robots[rid] = {**stale, **robots.get(rid, {})}\n        with _assistant_targets_lock:\n            targets = _assistant_targets_load()\n            if source_rid in targets and rid not in targets:\n                targets[rid] = bool(targets[source_rid])\n                _assistant_targets_save()\n    payload = {\n'''
if old not in s: raise SystemExit('connect rid block not found')
s=s.replace(old,new,1)

# Do not reconnect a worker that is already healthy on the requested address.
old='''        slot = _allocate_worker(rid, address)\n        result = worker_request_at(slot["base_url"], "/api/connect", method="POST", payload=payload,\n                                   timeout=ALPHA_WORKER_CONNECT_TIMEOUT)\n        ok = bool(result.get("connected"))\n        error = result.get("error")\n'''
new='''        slot = _allocate_worker(rid, address)\n        existing_status = _worker_status(slot, timeout=1.5) or {}\n        existing_device = existing_status.get("device") or {}\n        existing_address = str(existing_device.get("address") or "").strip()\n        if existing_status.get("connected") and existing_address == address:\n            ok = True\n            error = None\n            log.debug("Reusing healthy worker port=%s address=%s", slot.get("port"), address)\n        else:\n            result = worker_request_at(\n                slot["base_url"], "/api/connect", method="POST", payload=payload,\n                timeout=ALPHA_WORKER_CONNECT_TIMEOUT,\n            )\n            ok = bool(result.get("connected"))\n            error = result.get("error")\n'''
if old not in s: raise SystemExit('connect request block not found')
s=s.replace(old,new,1)

# 3) Dedupe connected worker sessions by physical IP. Lowest worker port wins.
start=s.index('def _connected_slots() -> list[dict[str, Any]]:')
end=s.index('\n\ndef _sync_robot_connection_flags()', start)
old_block=s[start:end]
new_block=r'''def _connected_slots() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    duplicate_slots: list[tuple[dict[str, Any], str, int]] = []
    seen_by_address: dict[str, dict[str, Any]] = {}
    with _worker_pool_lock:
        slots = sorted(_worker_slots.values(), key=lambda item: int(item.get("port") or 0))
    for slot in slots:
        status = _worker_status(slot, timeout=1.0)
        if not status or not status.get("connected"):
            continue
        device = status.get("device") or {}
        address = str(device.get("address") or slot.get("address") or "").strip()
        if address:
            slot["address"] = address
            winner = seen_by_address.get(address)
            if winner is not None:
                duplicate_slots.append((slot, address, int(winner.get("port") or 0)))
                continue
            seen_by_address[address] = slot
        result.append({**slot, "status": status})

    # Defensive cleanup: even if old state/races created two SDK sessions for the
    # same robot, keep one and release the duplicate immediately.
    for slot, address, winner_port in duplicate_slots:
        try:
            worker_request_at(slot["base_url"], "/api/release", method="POST", payload={}, timeout=6)
        except Exception as exc:
            log.warning("Duplicate worker release failed port=%s address=%s: %s", slot.get("port"), address, exc)
        with _worker_pool_lock:
            slot["robot_id"] = None
            slot["address"] = None
            slot["reserved"] = False
        log.warning(
            "Released duplicate SDK session address=%s duplicate_port=%s winner_port=%s",
            address, slot.get("port"), winner_port,
        )
    return result
'''
s=s[:start]+new_block+s[end:]

# 4) Wake phase: biased ASR sometimes drops the second token and returns only Hello.
needle='''    heard_tokens = heard_norm.split()\n    target_len = max(1, len(wake_norm.split()))\n'''
repl='''    heard_tokens = heard_norm.split()\n    # During the dedicated wake phase the recognizer is explicitly biased with\n    # "hello mini". Some firmware returns only "Hello." after hearing the full\n    # phrase. Accept this clipped first token, but only in this wake matcher.\n    if len(heard_tokens) == 1 and heard_tokens[0] in {"hello", "helo", "halo", "yellow"}:\n        if wake_norm.startswith("hello mini") or wake_norm.startswith("helo mini"):\n            return ""\n    target_len = max(1, len(wake_norm.split()))\n'''
if needle not in s: raise SystemExit('wake token marker not found')
s=s.replace(needle,repl,1)

p.write_text(s,encoding='utf-8',newline='\n')
print('BRIDGE_STABILITY_PATCHED')
print('BACKUP',bak)

# Worker reconnect is disabled: bridge is the single reconnect authority.
sp=Path(r'D:\KB\english-robot-rag\alphamini-web\scripts\start.ps1')
sbak=sp.with_name('start.pre-single-reconnect-owner.ps1')
if not sbak.exists(): shutil.copy2(sp,sbak)
ss=sp.read_text(encoding='utf-8-sig')
marker="$env:ALPHA_AUTO_CONNECT_INTERVAL = '1.5'\n"
if "$env:ALPHA_AUTO_RECONNECT = 'false'" not in ss:
    if marker not in ss: raise SystemExit('start reconnect marker not found')
    ss=ss.replace(marker,marker+"$env:ALPHA_AUTO_RECONNECT = 'false'\n",1)
sp.write_text(ss,encoding='utf-8',newline='\n')
print('START_SINGLE_OWNER_PATCHED')
print('BACKUP',sbak)
