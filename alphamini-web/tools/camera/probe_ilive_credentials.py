import hashlib, json, time, uuid, urllib.parse, urllib.request

BASE="https://apis.ubtrobot.com/"
APP_ID="100020011"
APP_KEY="baf41941a0544a8bb66b6b22140ef4a8"
CANDIDATES=["EAA007UBT10000291","UBT10000291","10000291"]

def get_json(url, headers=None, timeout=15):
    req=urllib.request.Request(url,headers=headers or {},method="GET")
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8","replace"))

try:
    _,tsj=get_json(BASE+"v1/client-auth-service/api/timestamp")
    sign_seconds=int(tsj.get("timestamp") or time.time())
except Exception:
    sign_seconds=int(time.time())

for sid in CANDIDATES:
    ms=int(time.time()*1000)
    user=sid+"ilive"
    query=urllib.parse.urlencode({
        "signature": hashlib.md5(("IM$SeCrET"+str(ms)).encode()).hexdigest(),
        "time": str(ms),
        "userId": user,
        "channel": "ALPHAMINI",
    })
    nonce=uuid.uuid4().hex[:8]
    digest=hashlib.md5((str(sign_seconds)+APP_KEY+nonce+sid).encode()).hexdigest()
    headers={
        "X-UBT-AppId":APP_ID,
        "X-UBT-DeviceId":sid,
        "X-UBT-Sign":f"{digest} {sign_seconds} {nonce} v2",
        "Connection":"keep-alive",
        "platform":"2",
        "phoneModel":"AlphaMiniWeb",
        "systemVersion":"Windows",
        "appVersion":"3.2.0",
        "User-Agent":"AlphaMiniWeb/1.0",
    }
    url=BASE+"im/getInfo?"+query
    try:
        status,data=get_json(url,headers)
        safe={"status":status,"sid":sid,"keys":list(data.keys()),"data":data}
        # userSig is a credential; don't print the full value.
        rm=safe["data"].get("returnMap") if isinstance(safe["data"],dict) else None
        if isinstance(rm,dict) and rm.get("userSig"):
            rm["userSig_preview"]=str(rm["userSig"])[:24]+"..."
            rm["userSig_len"]=len(str(rm["userSig"]))
            rm.pop("userSig",None)
        print(json.dumps(safe,ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"sid":sid,"error":repr(e)}))
