import argparse
import ipaddress
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "workers"))
sys.path.insert(0, str(ROOT / "sdk"))

from windows_alpha_worker import _pypi_script_command

class Handler(BaseHTTPRequestHandler):
    result = None
    done = threading.Event()
    def do_POST(self):
        if self.path != "/volume-diagnostics":
            self.send_error(404)
            return
        if str(self.client_address[0]) != str(self.server.robot_ip):
            self.send_error(403)
            return
        try:
            data = self.rfile.read(min(32768, int(self.headers.get("Content-Length") or "0")))
            Handler.result = json.loads(data)
            Handler.done.set()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")
        except Exception:
            self.send_error(400)
    def log_message(self, *args):
        return

ROBOT_SCRIPT = r'''
import os,sys,json,shutil,subprocess,glob,urllib.request
def exists(path):
    try: return os.path.exists(path)
    except Exception: return False
result={'platform':sys.platform,'python':sys.version.split()[0],
        'uname':str(os.uname()) if hasattr(os,'uname') else None,
        'path':os.environ.get('PATH'),
        'cmds':{},'paths':{},'proc':{},'env':{}}
for cmd in ('dumpsys','amixer','tinymix','pactl','wpctl','aplay','alsamixer','alsactl','settings','service','getprop','busybox'):
    result['cmds'][cmd]=shutil.which(cmd)
for path in ('/system/bin/dumpsys','/usr/bin/amixer','/bin/amixer','/usr/bin/tinymix',
             '/system/bin','/etc/asound.conf','/proc/asound','/dev/snd',
             '/sys/class/sound','/usr/bin','/usr/local/bin','/tmp'):
    result['paths'][path]=exists(path)
try: result['proc']['asound_cards']=open('/proc/asound/cards').read()[:2000]
except Exception as e: result['proc']['asound_error']=str(e)[:120]
for k in ('LD_LIBRARY_PATH','ANDROID_ROOT','ANDROID_DATA','PULSE_SERVER'):
    result['env'][k]=os.getenv(k)
try:
    proc=subprocess.run(['/system/bin/dumpsys','audio'],capture_output=True,timeout=9)
    out=proc.stdout.decode('utf-8','ignore')
    result['dump']={'exit':proc.returncode,'size':len(out),
         'stderr':proc.stderr.decode('utf-8','ignore')[:700],
         'first':out[:450],
         'music':out[max(0,out.find('STREAM_MUSIC')-75):out.find('STREAM_MUSIC')+1300] if 'STREAM_MUSIC' in out else ''}
except Exception as e:
    result['dump']={'error':str(e)}
try:
    result['proc']['sound_paths']=glob.glob('/proc/asound/*')[:30]
except Exception: pass
result['paths']['/system/bin/settings']=exists('/system/bin/settings')
result['paths']['/system/bin/cmd']=exists('/system/bin/cmd')
result['paths']['/system/bin/service']=exists('/system/bin/service')
result['cmds']['termux-volume']=shutil.which('termux-volume')
result['cmds']['termux-audio-info']=shutil.which('termux-audio-info')
result['volume_reads']={}
for label,cmd in (
    ('settings_music',['/system/bin/sh','/system/bin/settings','get','system','volume_music']),
    ('settings_music_speaker',['/system/bin/sh','/system/bin/settings','get','system','volume_music_speaker']),
    ('settings_music_headphone',['/system/bin/sh','/system/bin/settings','get','system','volume_music_headset']),
    ('settings_global',['/system/bin/sh','/system/bin/settings','get','global','volume_music']),
    ('settings_system',['/system/bin/sh','/system/bin/settings','list','system']),
    ('termux_volume',['termux-volume']),
    ('cmd_audio',['/system/bin/cmd','audio','help']),
    ('prop_version',['/system/bin/getprop','ro.build.version.release']),
    ('binder_music_step',['/system/bin/service','call','audio','8','i32','3']),
    ('binder_music_min',['/system/bin/service','call','audio','9','i32','3']),
    ('binder_music_max',['/system/bin/service','call','audio','10','i32','3']),
):
    try:
        proc=subprocess.run(cmd,capture_output=True,timeout=5, env=dict(os.environ, PATH='/system/bin:/system/xbin:'+os.environ.get('PATH','')))
        out=proc.stdout.decode('utf-8','ignore')
        if label=='settings_system':
            out='\\n'.join(x for x in out.splitlines() if 'volume' in x.lower())[:1700]
        result['volume_reads'][label]={'exit':proc.returncode,'out':out[:1700],
            'err':proc.stderr.decode('utf-8','ignore')[:400]}
    except Exception as e:
        result['volume_reads'][label]={'error':str(e)[:130]}
req=urllib.request.Request(CALLBACK_URL, data=json.dumps(result).encode(),headers={'Content-Type':'application/json'},method='POST')
urllib.request.urlopen(req,timeout=10).read()
'''


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("--robot-ip", required=True)
    arg.add_argument("--lan-ip", required=True)
    arg.add_argument("--real-probe", action="store_true")
    args = arg.parse_args()
    robot_ip = str(ipaddress.ip_address(args.robot_ip))
    lan_ip = str(ipaddress.ip_address(args.lan_ip))
    server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    server.robot_ip = robot_ip
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{lan_ip}:{server.server_address[1]}/volume-diagnostics"
    if args.real_probe:
        from robot_volume_probe import make_probe_script
        script = make_probe_script(url)
        filename = "alpha_volume_probe_verify.py"
    else:
        script = ("CALLBACK_URL = " + repr(url) + "\n" + ROBOT_SCRIPT).encode()
        filename = "alpha_volume_diag_readonly.py"
    try:
        _pypi_script_command(robot_ip, 8, filename, script, timeout=11)
        _pypi_script_command(robot_ip, 10, filename, None, timeout=11)
        if Handler.done.wait(12):
            print(json.dumps(Handler.result, ensure_ascii=True, indent=2))
        else:
            print("NO_CALLBACK")
            raise SystemExit(2)
    finally:
        server.shutdown()
        server.server_close()

if __name__ == "__main__":
    main()
