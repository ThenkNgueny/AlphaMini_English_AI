"""Local stdio MCP facade for the exact same tools used by Alpmini Chat.
No remote endpoint, shell execution, or arbitrary URL/filename is exposed.
"""
from __future__ import annotations
import json,re
from typing import Literal
from urllib.parse import quote
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from mcp.server import MCPServer
from .listening_tools import find_listening,prepare_playback,resolve_text

mcp=MCPServer("Alpmini Listening",version="1.0.0",instructions="Find the exact registered SGK listening track before playing. Ask if multiple candidates. Never guess missing recordings or robot identity.")
BASE="http://127.0.0.1:8000"
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def _api(path,body=None):
    opener=build_opener(ProxyHandler({}),NoRedirect())
    req=Request(BASE+path,data=None if body is None else json.dumps(body).encode("utf8"),
                headers={"Content-Type":"application/json","Accept":"application/json"})
    try:
        with opener.open(req,timeout=15) as response:
            raw=response.read(262145)
            if len(raw)>262144:return {"status":"failed","message":"Response too large."}
            return json.loads(raw)
    except HTTPError as exc:
        return {"status":"blocked","http":exc.code,"message":"Alpmini refused the action; verify authorization and robot connection."}
    except (OSError,ValueError,URLError):
        return {"status":"failed","message":"Local Alpmini Web is unavailable."}

@mcp.tool()
def listening_find(grade:int,section_kind:Literal["unit","review","starter"]|None=None,
                   section_number:int|None=None,track:int|None=None,volume:int|None=None,
                   page:int|None=None,lesson:int|None=None,activity:int|None=None)->dict:
    """Find exact SGK audio tracks by grade, Unit/Review, Track, or spoken header labels. Does not start playback."""
    return find_listening(grade=grade,section_kind=section_kind,section_number=section_number,track=track,volume=volume,page=page,lesson=lesson,activity=activity)

@mcp.tool()
def listening_resolve(question:str,grade_scope:int|None=None,unit_scope:int|None=None)->dict:
    """Resolve an explicit Vietnamese/English spoken playback command and return a verified action or clarification."""
    if len(question)>1000:return {"status":"clarify","message":"Use a short explicit listening request."}
    return resolve_text(question,grade_scope,unit_scope) or {"status":"clarify","message":"Specify a request to play a listening track."}

@mcp.tool()
def listening_transcript(track_id:str)->dict:
    """Read the SHA-verified local TXT script and distinguish MP3 from unverified PDF provenance."""
    from .verified_catalog import open_track
    if not isinstance(track_id,str) or not re.fullmatch(r"gs-\d{2}-(?:unit|review|starter)-\d+-track-\d+",track_id):
        return {"status":"not_found","message":"Invalid Track ID."}
    try:
        return {"status":"ok",**open_track(track_id)}
    except KeyError:
        return {"status":"not_found","message":"Track not registered."}
    except (ValueError,OSError,UnicodeError):
        return {"status":"integrity_error","message":"TXT verification failed."}

@mcp.tool()
def listening_robots()->dict:
    """List robot identifiers and connection state for explicit playback selection."""
    result=_api("/api/robot/robots")
    if "robots" not in result:return result
    return {"status":"ok","robots":[{k:r.get(k) for k in ("robot_id","name","connected") if k in r} for r in result["robots"] if isinstance(r,dict)]}

@mcp.tool()
def listening_play(track_id:str,target:Literal["web","robot"]="web",robot_id:str|None=None)->dict:
    """Prepare the verified MP3 for Web playback, or dispatch to one explicitly selected connected physical robot."""
    result=prepare_playback(track_id)
    if result.get("status")!="ready" or target=="web":return result
    if not robot_id or robot_id=="web" or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",robot_id):
        return {"status":"clarify","message":"Select exactly one connected robot_id first."}
    return _api("/api/robot/robots/"+quote(robot_id,safe="")+"/listening/play",{"track_id":track_id})

@mcp.tool()
def listening_robot_status(robot_id:str)->dict:
    """Get the current playback delivery status; never claims physical speaker success."""
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",robot_id) or robot_id=="web":
        return {"status":"clarify","message":"Select a physical robot."}
    return _api("/api/robot/robots/"+quote(robot_id,safe="")+"/listening/status")

@mcp.tool()
def listening_stop(robot_id:str)->dict:
    """Stop listening playback on one explicitly selected physical robot."""
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",robot_id) or robot_id=="web":
        return {"status":"clarify","message":"Select a physical robot."}
    return _api("/api/robot/robots/"+quote(robot_id,safe="")+"/listening/stop",{})

if __name__=="__main__":
    mcp.run(transport="stdio")
