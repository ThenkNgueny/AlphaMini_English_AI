"""Local management of installed models, in the existing FastAPI app."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from src.llm import manager, cloud_provider

router=APIRouter(prefix="/api/llm",tags=["LLM"])

class Settings(BaseModel):
    model_config=ConfigDict(extra="forbid")
    default_model:str
    robot_model:str|None=None
    speech_mode:str="hybrid"

def local(request):
    if not request.client or request.client.host!="127.0.0.1" or request.headers.get("host")!="127.0.0.1:8000":
        raise HTTPException(403,"Local only")
    if request.headers.get("origin","http://127.0.0.1:8000")!="http://127.0.0.1:8000" or request.headers.get("sec-fetch-site") in {"cross-site","same-site"}:
        raise HTTPException(403,"Origin not allowed")
    if request.method=="POST" and request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json":
        raise HTTPException(415,"JSON required")

@router.get("/status")
def status(request:Request):
    local(request)
    try:return manager.status()
    except (OSError,ValueError,TypeError,KeyError):raise HTTPException(503,"Invalid local LLM configuration")

@router.post("/settings")
def activate(body:Settings,request:Request):
    local(request)
    try:return {"settings":manager.activate(body.model_dump()),"verified":True}
    except (OSError,ValueError,KeyError,TypeError):raise HTTPException(409,"Model not installed, unavailable or failed JSON test. Previous configuration retained.")

class CloudSettings(BaseModel):
    """SecretStr prevents accidental key exposure via model repr or HTTP echoes."""
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=3, max_length=20)
    model: str = Field(min_length=1, max_length=128)
    robot_model: str = Field(default="", max_length=128)
    base_url: str = Field(default="", max_length=255)
    api_key: SecretStr = Field(default=SecretStr(""))

    def values(self):
        return {
            "provider": self.provider, "model": self.model,
            "robot_model": self.robot_model, "base_url": self.base_url,
            "api_key": self.api_key.get_secret_value(),
        }


@router.post("/cloud/test")
def cloud_test(body: CloudSettings, request: Request):
    local(request)
    try:
        return cloud_provider.test_connection(**body.values())
    except cloud_provider.CloudError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/cloud/activate")
def cloud_activate(body: CloudSettings, request: Request):
    local(request)
    try:
        # Never save a key or change the selected provider before this probe.
        config = cloud_provider.activate(**body.values())
        return {"verified": True, "cloud": config}
    except cloud_provider.CloudError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/cloud/disable")
def cloud_disable(request: Request):
    local(request)
    try:
        return {"cloud": cloud_provider.deactivate()}
    except cloud_provider.CloudError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/cloud/remove")
def cloud_remove(request: Request):
    local(request)
    try:
        return {"cloud": cloud_provider.remove()}
    except cloud_provider.CloudError as exc:
        raise HTTPException(409, str(exc)) from None

