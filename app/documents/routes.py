from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse

from app.core.access import principal
from app.documents import service

router = APIRouter(prefix="/documents", tags=["Private Verification Documents"])


@router.post("/", status_code=201)
def upload_document(response: Response, file: UploadFile = File(...),
                    document_type: Literal["identity_photo", "address_proof"] = Form("identity_photo"),
                    user=Depends(principal)):
    # Do not trust Content-Length, the extension, or a client-supplied file size.
    response.headers["Cache-Control"] = "no-store"
    data = file.file.read(service.MAX_BYTES + 1)
    return service.upload_document(user, data, file.content_type, document_type)


@router.get("/")
def documents(response: Response, agency_id: Optional[int] = Query(default=None, gt=0),
              actor_type: Optional[Literal["consumer", "agent"]] = None,
              actor_id: Optional[int] = Query(default=None, gt=0), user=Depends(principal)):
    response.headers["Cache-Control"] = "no-store"
    return service.list_documents(user, agency_id, actor_type, actor_id)


@router.get("/{document_id}/file")
def document_file(document_id: int, user=Depends(principal)):
    path, record = service.get_document_file(document_id, user)
    extension = "jpg" if record["mime_type"] == "image/jpeg" else "png"
    return FileResponse(path, media_type=record["mime_type"], filename=f"document-{document_id}.{extension}",
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; sandbox"})
