from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
OUT=Path(r'D:\KB\tools\robot_probe_payload.bin')
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n=int(self.headers.get('Content-Length','0') or 0)
        data=self.rfile.read(n)
        OUT.write_bytes(data)
        self.send_response(200); self.end_headers(); self.wfile.write(b'OK')
    def log_message(self, fmt, *args):
        print('%s - %s' % (self.client_address[0], fmt%args), flush=True)
HTTPServer(('0.0.0.0',8799),H).serve_forever()
