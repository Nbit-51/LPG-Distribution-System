import hashlib
import io
import importlib.util
import tempfile
import unittest
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, Response, UploadFile
from PIL import Image, PngImagePlugin
from starlette.datastructures import Headers

from app.core.access import principal
from app.documents import routes, service


CONSUMER = {"kind": "consumer", "id": 3, "agency_id": 1}
AGENT = {"kind": "agent", "id": 7, "agency_id": 1, "approval_status": "pending"}
ADMIN = {"kind": "admin", "id": 1, "agency_id": 1, "role": "agency_admin"}


def photo(image_format="PNG", text_metadata=False):
    output = io.BytesIO()
    image = Image.new("RGB", (32, 24), "#7c9f8a")
    kwargs = {}
    if text_metadata and image_format == "PNG":
        info = PngImagePlugin.PngInfo()
        info.add_text("IdentityNumber", "SENSITIVE-NUMBER")
        info.add_text("OriginalFilename", "private-original.png")
        kwargs["pnginfo"] = info
    if text_metadata and image_format == "JPEG":
        exif = Image.Exif()
        exif[0x010E] = "SENSITIVE-NUMBER"
        kwargs["exif"] = exif
    image.save(output, format=image_format, **kwargs)
    return output.getvalue()


class DocumentDB:
    def __init__(self):
        self.records = {}
        self.calls = []
        self.count = 0
        self.owner_agency = 1
        self.active = True

    def query(self, sql, params=(), fetch=True):
        query = " ".join(sql.lower().split())
        self.calls.append((query, params))
        if " as actor_id,agency_id,is_active from " in query:
            return [{"actor_id": params[0], "agency_id": self.owner_agency, "is_active": self.active}]
        if query.startswith("select agency_id from agencies"):
            return [{"agency_id": params[0]}]
        if query.startswith("select count(*)"):
            return [{"total": self.count}]
        if query.startswith("insert into verification_documents"):
            record = dict(zip(("actor_type", "actor_id", "agency_id", "document_type", "storage_key", "mime_type", "sha256", "size_bytes"), params))
            document_id = len(self.records) + 1
            record.update(document_id=document_id, created_at=datetime(2026, 10, 16, 12, 0))
            self.records[document_id] = record
            return document_id
        if query.startswith("select * from verification_documents"):
            return [dict(self.records[params[0]])] if params[0] in self.records else []
        if query.startswith("select d.*"):
            return [dict(row) for row in self.records.values()]
        raise AssertionError("Unexpected SQL: " + query)


class PrivateDocumentTests(unittest.TestCase):
    def setUp(self):
        test_root = (Path(__file__).resolve().parents[1] / ".pytest_cache").resolve()
        test_root.mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix="document-test-", dir=test_root)
        assert Path(self.directory.name).resolve().parent == test_root
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / "private"
        self.db = DocumentDB()
        mocks = [patch.object(service, "settings", SimpleNamespace(private_upload_dir=str(self.root))),
                 patch.object(service, "execute_query", self.db.query),
                 patch.object(service, "transaction", side_effect=lambda: nullcontext()),
                 patch.object(service, "audit")]
        self.mocks = [item.start() for item in mocks]
        for item in mocks:
            self.addCleanup(item.stop)

    def upload(self, actor=CONSUMER, image_format="PNG"):
        return service.upload_document(actor, photo(image_format, text_metadata=True),
                                       "image/png" if image_format == "PNG" else "image/jpeg")

    def test_png_metadata_is_removed_and_hash_matches_sanitized_bytes(self):
        result = self.upload()
        record = self.db.records[result["document_id"]]
        data = (self.root / record["storage_key"]).read_bytes()
        self.assertEqual(record["sha256"], hashlib.sha256(data).hexdigest())
        self.assertNotIn(b"SENSITIVE-NUMBER", data)
        self.assertNotIn(b"private-original", data)
        with Image.open(io.BytesIO(data)) as image:
            self.assertNotIn("IdentityNumber", image.info)
            self.assertEqual(image.size, (32, 24))

    def test_jpeg_exif_is_removed(self):
        result = self.upload(image_format="JPEG")
        record = self.db.records[result["document_id"]]
        with Image.open(self.root / record["storage_key"]) as image:
            self.assertFalse(image.getexif())
            self.assertEqual(image.format, "JPEG")

    def test_storage_random_filename_and_private_metadata_response(self):
        result = self.upload()
        key = self.db.records[1]["storage_key"]
        self.assertRegex(key, r"^[a-f0-9]{64}\.png$")
        self.assertNotIn("storage_key", result)
        self.assertNotIn("sha256", result)
        self.assertNotIn("filename", result)
        self.assertEqual(result["review_status"], "submitted")
        self.assertEqual(result["actor_type"], "consumer")
        self.assertNotIn("SENSITIVE-NUMBER", str(self.mocks[-1].call_args))
        self.assertNotIn("private-original", str(self.mocks[-1].call_args))

    def test_pending_agent_can_upload_without_becoming_approved(self):
        result = self.upload(AGENT)
        self.assertEqual(result["actor_type"], "agent")
        self.assertEqual(AGENT["approval_status"], "pending")
        self.assertFalse(any("update delivery_agents" in query for query, _ in self.db.calls))

    def test_admin_cannot_upload_documents_on_behalf_of_others(self):
        with self.assertRaises(HTTPException) as caught:
            self.upload(ADMIN)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertFalse(self.root.exists())

    def test_actor_agency_is_verified_from_database(self):
        self.db.owner_agency = 2
        with self.assertRaises(HTTPException) as caught:
            self.upload()
        self.assertEqual(caught.exception.status_code, 403)

    def test_inactive_owner_cannot_upload(self):
        self.db.active = False
        with self.assertRaises(HTTPException):
            self.upload()

    def test_actual_bytes_over_limit_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            service.sanitize_photo(b"x" * (service.MAX_BYTES + 1), "image/png")
        self.assertEqual(caught.exception.status_code, 413)

    def test_svg_pdf_and_other_mime_types_rejected_explicitly(self):
        for mime in ("image/svg+xml", "application/pdf", "text/html", "application/octet-stream"):
            with self.subTest(mime=mime), self.assertRaises(HTTPException) as caught:
                service.sanitize_photo(photo(), mime)
            self.assertEqual(caught.exception.status_code, 415)
            self.assertIn("SVG and PDF", caught.exception.detail)

    def test_svg_pdf_and_corrupt_bytes_cannot_spoof_png_content_type(self):
        for payload in (b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", b"%PDF-1.7", b"not an image", photo()[:20]):
            with self.subTest(payload=payload[:10]), self.assertRaises(HTTPException) as caught:
                service.sanitize_photo(payload, "image/png")
            self.assertEqual(caught.exception.status_code, 415)

    def test_animation_is_rejected(self):
        output = io.BytesIO()
        first = Image.new("RGB", (16, 16), "red")
        first.save(output, format="PNG", save_all=True, append_images=[Image.new("RGB", (16, 16), "blue")], duration=100)
        with self.assertRaises(HTTPException) as caught:
            service.sanitize_photo(output.getvalue(), "image/png")
        self.assertEqual(caught.exception.status_code, 415)

    def test_pixel_limit_and_decoder_bombs_are_rejected(self):
        with patch.object(service, "MAX_PIXELS", 10), self.assertRaises(HTTPException) as caught:
            service.sanitize_photo(photo(), "image/png")
        self.assertEqual(caught.exception.status_code, 413)
        with patch.object(service.Image, "open", side_effect=Image.DecompressionBombError("bomb")), self.assertRaises(HTTPException) as caught:
            service.sanitize_photo(photo(), "image/png")
        self.assertEqual(caught.exception.status_code, 413)

    def test_public_static_storage_configuration_is_rejected(self):
        with patch.object(service, "settings", SimpleNamespace(private_upload_dir=str(service.PUBLIC_ROOT / "secret"))):
            with self.assertRaises(HTTPException) as caught:
                service.private_root()
        self.assertEqual(caught.exception.status_code, 503)

    def test_path_traversal_and_untrusted_storage_keys_rejected(self):
        for key in ("../secret.png", "C:/secret.png", "../../" + "a" * 64 + ".png", "photo.svg", "a" * 64 + ".pdf"):
            with self.subTest(key=key), self.assertRaises(HTTPException):
                service.storage_path(key)

    def test_write_is_cleaned_up_when_database_operation_fails(self):
        self.mocks[-1].side_effect = RuntimeError("simulated audit transaction failure")
        with self.assertRaises(RuntimeError):
            self.upload()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_document_quota_is_enforced_before_file_write(self):
        self.db.count = service.MAX_DOCUMENTS
        with self.assertRaises(HTTPException) as caught:
            self.upload()
        self.assertEqual(caught.exception.status_code, 409)
        self.assertFalse(self.root.exists())

    def test_owner_and_scoped_admin_can_read(self):
        result = self.upload()
        path, record = service.get_document_file(result["document_id"], CONSUMER)
        self.assertTrue(path.is_file())
        self.assertEqual(service.get_document_file(record["document_id"], ADMIN)[0], path)
        self.assertEqual(service.get_document_file(record["document_id"], {**ADMIN, "role": "superadmin", "agency_id": None})[0], path)

    def test_other_owner_role_same_numeric_id_and_other_agency_cannot_read(self):
        result = self.upload()
        for user in ({**CONSUMER, "id": 4}, {**AGENT, "id": 3}, {**ADMIN, "agency_id": 2}):
            with self.subTest(user=user), self.assertRaises(HTTPException) as caught:
                service.get_document_file(result["document_id"], user)
            self.assertEqual(caught.exception.status_code, 403)

    def test_changed_owner_agency_is_not_treated_as_old_agency_document(self):
        self.upload()
        self.db.owner_agency = 2
        with self.assertRaises(HTTPException):
            service.get_document_file(1, ADMIN)

    def test_tampered_file_is_not_served(self):
        self.upload()
        path = self.root / self.db.records[1]["storage_key"]
        path.write_bytes(b"tampered")
        with self.assertRaises(HTTPException) as caught:
            service.get_document_file(1, CONSUMER)
        self.assertEqual(caught.exception.status_code, 409)

    def test_own_list_cannot_be_filtered_to_another_owner(self):
        with self.assertRaises(HTTPException):
            service.list_documents(CONSUMER, actor_id=4)
        with self.assertRaises(HTTPException):
            service.list_documents(CONSUMER, actor_type="agent")

    def test_admin_list_is_agency_filtered_in_sql(self):
        service.list_documents(ADMIN, actor_type="agent", actor_id=7)
        sql, params = self.db.calls[-1]
        self.assertIn("d.agency_id=%s", sql)
        self.assertIn("d.agency_id=coalesce(c.agency_id,a.agency_id)", sql)
        self.assertEqual(params, (1, "agent", 7))
        with self.assertRaises(HTTPException):
            service.list_documents(ADMIN, agency_id=2)

    def test_private_file_response_has_safe_headers_and_no_source_filename(self):
        self.upload()
        response = routes.document_file(1, CONSUMER)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertIn("document-1.png", response.headers["content-disposition"])
        self.assertNotIn("private-original", str(response.headers))

    def test_multipart_read_is_bounded_by_actual_bytes_not_declared_length(self):
        file = UploadFile(filename="do-not-log-this.png", file=io.BytesIO(b"x" * (service.MAX_BYTES + 100)),
                          headers=Headers({"content-type": "image/png", "content-length": "1"}))
        with self.assertRaises(HTTPException) as caught:
            routes.upload_document(Response(), file, "identity_photo", CONSUMER)
        self.assertEqual(caught.exception.status_code, 413)
        self.assertEqual(file.file.tell(), service.MAX_BYTES + 1)
        self.assertFalse(self.root.exists())

    def test_all_document_routes_require_principal(self):
        app = FastAPI()
        app.include_router(routes.router)
        document_routes = routes.router.routes
        self.assertEqual(len(document_routes), 3)
        for route in document_routes:
            self.assertIn(principal, [dependency.call for dependency in route.dependant.dependencies])
        self.assertIn("multipart/form-data", app.openapi()["paths"]["/documents/"]["post"]["requestBody"]["content"])

    def test_migration_creates_metadata_only_and_never_approves_accounts(self):
        path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "v005_documents.py"
        spec = importlib.util.spec_from_file_location("private_document_migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        queries = []
        module.migrate(lambda sql, **kwargs: queries.append(sql.lower()), lambda *args: None, lambda *args: None)
        self.assertEqual(len(queries), 1)
        self.assertIn("create table if not exists verification_documents", queries[0])
        self.assertNotIn("update ", queries[0])
        self.assertNotIn("blob", queries[0])


if __name__ == "__main__":
    unittest.main()
