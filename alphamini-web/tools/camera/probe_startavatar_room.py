import json, socket, subprocess, threading, time
HOST="0.0.0.0"; PORT=8899
box={}
ready=threading.Event()
def server():
    s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind((HOST,PORT));s.listen(1);s.settimeout(75);ready.set()
    try:
        c,a=s.accept();c.settimeout(10);chunks=[]
        while True:
            d=c.recv(65536)
            if not d:break
            chunks.append(d)
        raw=b"".join(chunks)
        box["peer"]=a[0]
        box["data"]=json.loads(raw.decode("utf-8","replace"))
        c.close()
    except Exception as e:box["error"]=repr(e)
    finally:s.close()
t=threading.Thread(target=server,daemon=True);t.start();ready.wait(3)
p=subprocess.run(
    ["python",r"D:\KB\english-robot-rag\alphamini-web\tools\camera\run_camera_bridge.py"],
    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=65,
    env={**__import__("os").environ,"PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION":"python"},
)
print("RUNNER",p.returncode,p.stdout[-6000:])
t.join(75)
print("CALLBACK",json.dumps(box,ensure_ascii=False,indent=2))
