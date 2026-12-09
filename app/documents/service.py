import hashlib
import io
import os
import re
import secrets
import warnings
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from app.config import settings
from app.core.access import scope
from app.core.events import audit
from app.database import execute_query, transaction


MAX_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_DOCUMENTS = 10
DOCUMENT_TYPES = {"identity_photo", "address_proof"}
MIME_TYPES = {"image/jpeg", "image/png"}
PUBLIC_ROOT = Path(__file__).resolve().parents[2] / "static"
SAFE_KEY = re.compile(r"^[a-f0-9]{64}\.(?:jpg|png)$")
METADATA_FIELDS = ("document_id", "actor_type", "actor_id", "agency_id", "document_type", "mime_type", "size_bytes", "created_at")


def metadata(record):
    return {**{field: record[field] for field in METADATA_FIELDS}, "review_status": "submitted"}


def _lookup_owner(kind, actor_id, lock=False):
    names = {"consumer": ("consumers", "consumer_id"), "agent": ("delivery_agents", "agent_id")}
    if kind not in names:
        raise HTTPException(403, "Only consumer and delivery-agent document owners are supported.")
    table, column = names[kind]
    rows = execute_query(f"SELECT {column} AS actor_id,agency_id,is_active FROM {table} WHERE {column}=%s" + (" FOR UPDATE" if lock else ""), (actor_id,))
    if not rows:
        raise HTTPException(404, "Document owner no longer exists.")
    return rows[0]


def upload_actor(user, lock=False):
    if user.get("kind") not in {"consumer", "agent"}:
        raise HTTPException(403, "Upload documents from your consumer or delivery-agent account.")
    owner = _lookup_owner(user["kind"], user["id"])
    scope(user, owner["agency_id"])
    if lock:
        execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s FOR UPDATE", (owner["agency_id"],))
        owner = _lookup_owner(user["kind"], user["id"], lock=True)
        scope(user, owner["agency_id"])
    if not owner["is_active"]:
        raise HTTPException(403, "This account is inactive.")
    return owner


def sanitize_photo(data, content_type):
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Identity photos must not exceed 4 MiB.")
    if content_type not in MIME_TYPES:
        raise HTTPException(415, "Only JPEG and PNG photos are accepted. SVG and PDF files are not supported.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                image_format = image.format
                if image_format not in {"JPEG", "PNG"}:
                    raise HTTPException(415, "The file must contain a JPEG or PNG photo.")
                width, height = image.size
                if width <= 0 or height <= 0 or width * height > MAX_PIXELS or max(width, height) > 8000:
                    raise HTTPException(413, "Photo dimensions exceed the safe limit of 16 megapixels and 8000 pixels per side.")
                if getattr(image, "n_frames", 1) != 1:
                    raise HTTPException(415, "Animated images are not accepted.")
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                mode = "RGB" if image_format == "JPEG" else "RGBA"
                # A fresh canvas discards EXIF, GPS, text chunks, ICC and other metadata.
                cleaned = Image.new(mode, image.size)
                cleaned.paste(image.convert(mode))
                output = io.BytesIO()
                cleaned.save(output, format=image_format, **({"quality": 90, "optimize": True} if image_format == "JPEG" else {"compress_level": 6}))
                result = output.getvalue()
    except HTTPException:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(413, "Photo dimensions exceed the safe image limit.")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, OverflowError):
        raise HTTPException(415, "The photo is corrupt or is not a supported JPEG/PNG image.")
    if len(result) > MAX_BYTES:
        raise HTTPException(413, "The processed photo exceeds 4 MiB. Choose a smaller photo.")
    return result, "image/jpeg" if image_format == "JPEG" else "image/png", ".jpg" if image_format == "JPEG" else ".png"


def private_root():
    root = Path(settings.private_upload_dir).expanduser().resolve()
    public = PUBLIC_ROOT.resolve()
    if root == public or public in root.parents:
        raise HTTPException(503, "Private document storage is misconfigured.")
    return root


def storage_path(storage_key):
    if not isinstance(storage_key, str) or not SAFE_KEY.fullmatch(storage_key):
        raise HTTPException(404, "Document file is unavailable.")
    root = private_root()
    path = (root / storage_key).resolve()
    if path.parent != root:
        raise HTTPException(404, "Document file is unavailable.")
    return path


def upload_document(user, data, content_type, document_type="identity_photo"):
    if document_type not in DOCUMENT_TYPES:
        raise HTTPException(422, "Choose identity_photo or address_proof as the document type.")
    upload_actor(user)
    cleaned, mime, extension = sanitize_photo(data, content_type)
    path = None
    created = False
    try:
        with transaction():
            owner = upload_actor(user, lock=True)
            count = execute_query("SELECT COUNT(*) AS total FROM verification_documents WHERE actor_type=%s AND actor_id=%s", (user["kind"], user["id"]))[0]["total"]
            if count >= MAX_DOCUMENTS:
                raise HTTPException(409, "This account has reached its document limit. Contact your agency for assistance.")
            root = private_root()
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            key = secrets.token_hex(32) + extension
            path = storage_path(key)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            created = True
            with os.fdopen(descriptor, "wb") as target:
                target.write(cleaned)
            document_id = execute_query("""INSERT INTO verification_documents
                (actor_type,actor_id,agency_id,document_type,storage_key,mime_type,sha256,size_bytes)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (user["kind"], user["id"], owner["agency_id"], document_type, key, mime,
                 hashlib.sha256(cleaned).hexdigest(), len(cleaned)), fetch=False)
            audit(user, "document.submitted", "verification_document", document_id,
                  {"document_type": document_type, "mime_type": mime, "size_bytes": len(cleaned)})
            return metadata(_get_record(document_id))
    except Exception as exc:
        if created and path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(exc, OSError):
            raise HTTPException(503, "Private document storage is unavailable.") from None
        raise


def _get_record(document_id):
    rows = execute_query("SELECT * FROM verification_documents WHERE document_id=%s", (document_id,))
    if not rows:
        raise HTTPException(404, "Document not found.")
    return rows[0]


def authorize_document(user, record):
    owner = _lookup_owner(record["actor_type"], record["actor_id"])
    if owner["agency_id"] != record["agency_id"]:
        raise HTTPException(403, "The document owner changed agencies. A new document submission is required.")
    if user["kind"] == "admin":
        scope(user, record["agency_id"])
    else:
        current = upload_actor(user)
        if (user["kind"] != record["actor_type"] or user["id"] != record["actor_id"]
                or current["agency_id"] != record["agency_id"]):
            raise HTTPException(403, "This document belongs to another account.")
    return record


def list_documents(user, agency_id=None, actor_type=None, actor_id=None):
    if actor_type is not None and actor_type not in {"consumer", "agent"}:
        raise HTTPException(422, "Document owner type must be consumer or agent.")
    clauses = ["d.agency_id=COALESCE(c.agency_id,a.agency_id)"]
    params = []
    if user["kind"] == "admin":
        agency_id = scope(user, agency_id)
        filters = (("d.agency_id", agency_id), ("d.actor_type", actor_type), ("d.actor_id", actor_id))
    else:
        owner = upload_actor(user)
        if ((agency_id is not None and agency_id != owner["agency_id"])
                or (actor_type is not None and actor_type != user["kind"])
                or (actor_id is not None and actor_id != user["id"])):
            raise HTTPException(403, "You may only list your own private documents.")
        filters = (("d.agency_id", owner["agency_id"]), ("d.actor_type", user["kind"]), ("d.actor_id", user["id"]))
    for column, value in filters:
        if value is not None:
            clauses.append(column + "=%s")
            params.append(value)
    rows = execute_query("""SELECT d.* FROM verification_documents d
        LEFT JOIN consumers c ON d.actor_type='consumer' AND c.consumer_id=d.actor_id
        LEFT JOIN delivery_agents a ON d.actor_type='agent' AND a.agent_id=d.actor_id
        WHERE """ + " AND ".join(clauses) + " ORDER BY d.document_id DESC LIMIT 100", tuple(params))
    return [metadata(row) for row in rows]


def get_document_file(document_id, user):
    record = authorize_document(user, _get_record(document_id))
    path = storage_path(record["storage_key"])
    try:
        if record["mime_type"] not in MIME_TYPES or not path.is_file():
            raise HTTPException(404, "Document file is unavailable.")
        size = path.stat().st_size
        if size != record["size_bytes"] or size > MAX_BYTES:
            raise HTTPException(409, "Document integrity check failed. Contact your agency.")
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(65536):
                hasher.update(chunk)
        if hasher.hexdigest() != record["sha256"]:
            raise HTTPException(409, "Document integrity check failed. Contact your agency.")
    except OSError:
        raise HTTPException(404, "Document file is unavailable.") from None
    return path, record
