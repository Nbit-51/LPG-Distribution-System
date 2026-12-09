# Private Identity Photos

## Current Status

Source inspected: `app/documents/routes.py`, `app/documents/service.py`,
`migrations/versions/v005_documents.py`, `app/config.py` and `app/main.py`.
The document router is registered. All 16 disposable-MySQL
API check groups passed, including photo upload/listing, authorized owner/admin
downloads with `no-store`, and denial of other owners/other-agency administrators.
Clean installation and `pip check` succeeded in `.venv-rebuild` on Python 3.14.2.
The full suite finished with 160 passed, 1 optional Playwright mock-browser fixture
skipped and 159 subtests. The final non-serve integration rerun passed the upload
request-size guards and cleaned up its own database/photos. Local checks do not
establish compliant hosted storage.

## Source Contract

All routes depend on the authenticated principal. The router declares:

| Route | Contract |
| --- | --- |
| `POST /documents/` | Multipart `file` plus `document_type`, default `identity_photo`; `address_proof` is the other supported type. Consumer/agent uploads apply to their own active account. |
| `GET /documents/` | Owners list only their own metadata. Administrators are agency-scoped, with optional `agency_id`, `actor_type` and `actor_id` filters. At most 100 records are returned. |
| `GET /documents/{document_id}/file` | Owner or scoped administrator download after file-size/SHA-256 integrity checks. Uses a generated download name and no-store headers, not a public static URL. |

With browser `FormData`, let the browser set multipart `Content-Type` and its
boundary. Do not manually set it to `application/json` or a boundary-less multipart
value. Use the bearer token for downloads; opening a plain public link does not
supply authorization. Never put tokens in URL query strings.

The application middleware requires a numeric `Content-Length` for document POSTs:
missing/non-numeric length returns **411**, and a declared multipart request above
**5 MiB (5,242,880 bytes)** returns **413** before route handling. This request-header
limit is distinct from the 4 MiB actual photo limit below; it is not chunked-upload
support. Configure an ingress request-body limit too, rather than relying only on
a client-supplied length. The file reader independently bounds actual photo bytes.

The implementation accepts JPEG/PNG MIME types and verifies the decoded image
format, not the filename extension. SVG, PDF, animated/corrupt images and unsafe
dimensions are rejected. Input and re-encoded output must each be at most
**4 MiB (4,194,304 bytes)**. Images are limited to 16 megapixels and 8,000 pixels
per side. Pillow verifies/decodes the photo and writes a fresh image to strip EXIF,
GPS and other embedded metadata. There is a limit of ten documents per account.
The disposable API run covers the successful photo/access path, not every
adversarial-image case. The full-suite result and the successful final request-size
integration rerun remain separate evidence.
These controls are not malware scanning or identity verification.

Metadata exposes owner/agency, document type, MIME, size, creation time and a
derived `review_status: submitted`; it does not expose storage keys, original
filenames or document numbers. `submitted` is not a separate persisted approval
state. Uploading a photo does **not** approve KYC or an agent. The existing manual
review workflows remain authoritative. There is no document review/delete API
or third-party identity-validation provider in these files.

## Private Storage

`PRIVATE_UPLOAD_DIR` defaults to `private_uploads` relative to the working directory.
For deployment, set an absolute persistent directory outside `static` and every
other publicly served path. The service rejects a resolved path inside `static`,
uses random storage names and restrictive filesystem creation modes, and checks
resolved file paths. Also configure the host's filesystem permissions/Windows ACLs;
application checks are not a replacement for storage isolation or encryption.

`v005_documents` stores only metadata and file checksums in MySQL. Back up the
matching filesystem bytes as well as database rows, encrypt/protect both backups,
and test restoring the pair. Ephemeral storage loses photos on redeployment.
Multiple workers/instances must see the same private storage. An object-storage
adapter, retention/deletion policy and storage encryption/key-management workflow
are not provided by this module. Set those operational policies before accepting
real identity documents.

Assign a storage/data owner, define retention and authorized deletion (including
backup expiry), review agency administrator/viewer access regularly, and restrict
host backup access. A private path plus a passing test is not a compliance program.
The current API has no self-service deletion/retention process; do not promise one.

Owner/agency changes are checked on access; documents recorded under a previous
agency are not silently reassigned. New submission is required after an agency
change. Ordinary file-write/DB failures attempt to remove the newly written file,
but filesystem and database commits are not one atomic transaction: crash recovery
and orphan-file reconciliation need an operational procedure.

See [Integration Checks](INTEGRATION.md) for completed checks and remaining verification, and
[Migrations](MIGRATIONS.md) for explicit migration/backup steps. Nothing in this
guide authorizes applying migrations to production.
