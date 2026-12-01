from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
s=p.read_text(encoding='utf-8-sig')
old='''                    _assistant_wait_for_action_completion(slot, sequence, stop_event, timeout=45.0)\n                except Exception as exc:\n'''
new='''                    _assistant_wait_for_action_completion(slot, sequence, stop_event, timeout=45.0)\n                    _assistant_update(robot_id, active_dance=None)\n                    # Let companion music / motor audio tail off before wake ASR\n                    # opens again, otherwise Mini can hear its own song ending.\n                    if stop_event.wait(0.8):\n                        break\n                except Exception as exc:\n'''
if old not in s: raise SystemExit('dance completion marker missing')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8',newline='\n')
print('DANCE_COOLDOWN_PATCHED')
