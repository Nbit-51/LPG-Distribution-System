# Database Migrations

The supported command is **`python -m app.migrations`**. Migrations are explicit;
server startup and normal HTTP requests do not alter the schema. Do not run old
`db_migration*.py`, SQL setup files, seed scripts or archived patches in production.

## Before Applying

1. Confirm the exact host, port, database and account without printing passwords.
2. Schedule a maintenance window and stop writes, including payment callbacks or
   other workers where needed. Record the current application revision.
3. Take a complete backup and test restoration to a different database. For an
   InnoDB database, a representative command is:

```text
mysqldump --host=DB_HOST --port=3306 --user=BACKUP_USER --password --single-transaction --routines --triggers --events --result-file=lpg-before-rebuild.sql DB_NAME
```

Replace uppercase placeholders with the intended host/user/database. `--password`
prompts; never put its value on the command line. Keep the backup encrypted and
outside the repository. `--result-file` avoids shell text-encoding redirection issues.
Quiesce writes for a consistent restore point; nontransactional tables need a
separately reviewed backup strategy. Verify the command exits successfully and
the restored schema/data are usable before proceeding.

4. Rehearse the exact migrations against a restored copy, not the live database.
5. Use a migration account with the required DDL, view and data-change privileges.
   The normal web runtime should not need DDL permissions.

## Apply And Verify

```text
python -m app.migrations --check
python -m app.migrations
python -m app.migrations --check
```

`--check` lists pending revisions without applying their bodies, **but is not
strictly read-only**: it obtains the migration lock and creates `schema_migrations`
if absent. Do not treat it as a zero-write production inspection command.

The runner uses a MySQL advisory lock, stores a SHA-256 checksum per applied
revision, and refuses changed applied revisions. Apply from a controlled release
step, not concurrently from every web process. The final check should report
`Pending: none`; also verify application readiness and representative scoped reads.

## Current Revisions

| Revision | Purpose and preservation notes |
| --- | --- |
| `v001_core` | Creates absent baseline tables/views and missing indexes/token timestamps; inserts missing default policies. Does not seed users or demo accounts. |
| `v002_payments` | Adds payments, paise wallet accounts/ledger, refunds, webhook events, addresses/preferences and booking/invoice metadata. Does not import legacy wallet balances. |
| `v003_delivery` | Adds pending agent approvals, assignment/event/verification tables and support history. Agents require manual review; old QR records do not become new delivery proofs. |
| `v004_inventory` | Adds reservations, balances, movements and agency policy versions. Initializes opening reservations from existing allocations; does not fabricate historical movements. |
| `v005_documents` | Private photo metadata table/index with owner/agency, random storage key, MIME, SHA-256 and bounded size. Bytes stay in `PRIVATE_UPLOAD_DIR`; it does not upload files or approve KYC/agents. |
| `v006_performance_indexes` | Additive composite indexes across `bookings` (`agency_id, created_at`, `agency_id, delivery_status`), `invoices` (`agency_id, payment_status`, `booking_id`), `consumers` (`agency_id, kyc_status`), and `allocations` (`allocated_at, allocation_id`). Idempotent via `add_index`. |

Existing legacy data/schema may still require reconciliation. In particular, old
bookings without trusted paise totals cannot be dispatched by bypassing payment
checks, and inconsistencies in old allocation records are not certified away by
the migration. Review them before resuming affected workflows.

## Failure And Rollback

MySQL DDL commits implicitly. The runner is **not** one atomic, reversible migration
transaction and has no automatic `down` command. A failed revision can leave some
DDL applied. Preserve logs, inspect the current state on a restored copy, and retry
only after confirming the revision can safely resume. Never edit a recorded checksum
or delete migration records to force a rerun.

Rollback means stopping writes, restoring a verified backup to a controlled target,
and deploying the compatible application/configuration together. Restore with a
MySQL client against the confirmed target, for example `SOURCE /path/to/backup.sql`
from an authenticated MySQL session. Account for any post-backup writes before
switching traffic; do not silently discard transactions. Add a new versioned
revision for a forward fix, rather than changing an already applied file.

The 16-group disposable local MySQL API run passed, including `v005_documents`
and no-op migration reapplication. The full suite also completed; newly added
411/413 request-size integration assertions still need the final non-serve rerun.
See [Integration Checks](INTEGRATION.md) for the separate results. No production
migration was applied.
Back up private-photo bytes together with the matching database metadata before
any subsequent release or restore; a SQL dump alone does not preserve the images.
