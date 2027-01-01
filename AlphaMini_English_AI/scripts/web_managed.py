"""Windows on-demand Web service controller, independent of MCP job timeouts."""
from __future__ import annotations
import hashlib, json, os, subprocess, sys
from pathlib import Path

class ManagedWebTask:
    def __init__(self, root: Path, port: int):
        self.root=root.resolve(); self.port=port
        key=hashlib.sha256(os.path.normcase(str(self.root)).encode("utf-8")).hexdigest()[:12]
        self.name=f"AlphaMini-Web-{key}-{port}"
        self.helper=self.root/"scripts"/"manage_web_task.ps1"
    def _call(self, action):
        if sys.platform!="win32":raise RuntimeError("Managed Web service requires Windows")
        exe=Path(os.environ.get("WINDIR",r"C:\\Windows"))/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        if not self.helper.is_file():raise RuntimeError("Missing managed Web task helper")
        run=subprocess.run([str(exe),"-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned",
            "-File",str(self.helper),"-Action",action,"-TaskName",self.name,
            "-ProjectRoot",str(self.root),"-Port",str(self.port)],
            cwd=self.root,capture_output=True,text=True,encoding="utf-8",errors="replace",
            timeout=35,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            raise RuntimeError((run.stderr.strip() or run.stdout.strip() or "Task command failed")[-1000:])
        try:return json.loads(run.stdout.strip().splitlines()[-1])
        except (ValueError,IndexError) as exc:raise RuntimeError("Invalid Web task status") from exc
    def status(self):return self._call("Status")
    def ensure(self):return self._call("Ensure")
    def start(self):return self._call("Start")
    def stop(self):return self._call("Stop")
