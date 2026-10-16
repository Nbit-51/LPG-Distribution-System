import io
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.delivery_agents.routes import approved_agent, consumer
from app.qr import service

router = APIRouter(prefix="/qr", tags=["QR Codes"])


class GenerateQR(BaseModel):
    booking_id: int = Field(gt=0)


class ScanQR(BaseModel):
    token: str = Field(min_length=6, max_length=250)
    action: str = "view_details"
    agent_id: Optional[int] = None
    device_info: Optional[str] = Field(default=None, max_length=500)


@router.post("/generate")
def generate(body: GenerateQR, response: Response, user=Depends(consumer)):
    response.headers["Cache-Control"] = "no-store"
    result = service.generate_qr(body.booking_id, user)
    result.pop("png_bytes", None)
    return result


@router.post("/scan")
def scan(body: ScanQR, user=Depends(approved_agent)):
    if body.agent_id is not None and body.agent_id != user["id"]:
        raise HTTPException(403, "Agent identity is taken from the authenticated session.")
    return service.process_scan(body.token, body.action, user)


@router.get("/{booking_id}")
def get_qr(booking_id: int, response: Response, user=Depends(consumer)):
    response.headers["Cache-Control"] = "no-store"
    result = service.get_qr(booking_id, user)
    result.pop("png_bytes", None)
    return result


@router.get("/{booking_id}/download")
def download(booking_id: int, user=Depends(consumer)):
    result = service.get_qr(booking_id, user)
    return StreamingResponse(io.BytesIO(result["png_bytes"]), media_type="image/png",
                             headers={"Content-Disposition": f'attachment; filename="booking_{booking_id}_qr.png"', "Cache-Control": "no-store"})
