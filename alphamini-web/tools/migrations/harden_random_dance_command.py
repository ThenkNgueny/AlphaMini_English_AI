from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
s=p.read_text(encoding='utf-8-sig')
# Add two natural variants.
s=s.replace('''        "dance for me",\n        "can you dance",\n''','''        "dance for me",\n        "please dance for me",\n        "mini dance for me",\n        "can you dance",\n''',1)
# Make action waiting race-safe: require observing the queued/running sequence,
# or allow a short settle window before declaring a very short action finished.
old='''    deadline = time.monotonic() + max(5.0, timeout)\n    while time.monotonic() < deadline and not stop_event.is_set():\n        try:\n            metrics = worker_request_at(slot["base_url"], "/api/metrics", timeout=2.0)\n            aq = metrics.get("action_queue") or {}\n            running = aq.get("running") or {}\n            pending = aq.get("pending") or []\n            active = int(running.get("sequence") or -1) == int(sequence)\n            if not active:\n                active = any(int(item.get("sequence") or -1) == int(sequence) for item in pending)\n            if not active:\n                return True\n        except Exception:\n            # Keep the action best-effort; connection supervision handles real loss.\n            pass\n        if stop_event.wait(0.25):\n            return False\n'''
new='''    started = time.monotonic()\n    deadline = started + max(5.0, timeout)\n    seen_active = False\n    while time.monotonic() < deadline and not stop_event.is_set():\n        try:\n            metrics = worker_request_at(slot["base_url"], "/api/metrics", timeout=2.0)\n            aq = metrics.get("action_queue") or {}\n            running = aq.get("running") or {}\n            pending = aq.get("pending") or []\n            active = int(running.get("sequence") or -1) == int(sequence)\n            if not active:\n                active = any(int(item.get("sequence") or -1) == int(sequence) for item in pending)\n            if active:\n                seen_active = True\n            elif seen_active or (time.monotonic() - started) >= 1.5:\n                return True\n        except Exception:\n            # Keep the action best-effort; connection supervision handles real loss.\n            pass\n        if stop_event.wait(0.25):\n            return False\n'''
if old not in s: raise SystemExit('action wait block not found')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8',newline='\n')
print('PATCHED_VARIANTS_AND_WAIT')
