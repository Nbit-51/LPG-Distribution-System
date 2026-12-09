# Integration Checks

Run from the repository root after installing `requirements-dev.txt`.
Never run fixture/seeding checks against an operational database.

## Verification Status

Completed checks are tracked separately:

| Check | Outcome |
| --- | --- |
| Clean `.venv-rebuild`, Python 3.14.2 | Installation completed; `pip check` found no issues. |
| Offline full `pytest` suite (latest) | **175 passed, 1 skipped** (`RUN_FRONTEND_BROWSER_TESTS=1` opt-in Playwright fixture); **186 subtests** passed, including strict zero-inline-script CSP, JS AST checks (`node --check`), proxy IP trust, two-phase HTTP locks, waitlist, empty returns, forecast/rebalancing, SSE broker, and `v006` migration registry. |
| Disposable local MySQL API run | Historical run passed 16 check groups through `v005_documents` before recent rebuild additions; not re-executed in this workspace (no MySQL daemon running). Re-run `python -m scripts.verify_integration` against disposable local MySQL before release to verify `v006_performance_indexes`. |
| Live Playwright browser check | Not executed in this workspace (`playwright` Node package unavailable); verified earlier on 1265 x 712 desktop and 375 x 811 mobile builds. Re-run `RUN_FRONTEND_BROWSER_TESTS=1` in an environment with Playwright before release. |
| Production migration/deployment | Not performed or verified. |

Installation, API integration, the full suite and actual-browser checks are
separate evidence; none establishes external-provider or regulatory readiness.
The repository's deployment target remains Python 3.11.9, not the Python 3.14.2
interpreter used for this clean validation run. Reproduce on the intended hosting
interpreter before release.

`requirements.txt` now pins FastAPI 0.143.2, `python-multipart` 0.0.32 and
`python-jose` 3.5.0; authentication uses bcrypt directly.
Use the complete requirements files, not a selective upgrade of only those packages.

For repeatable checks, use the activated isolated environment rather than a global
interpreter with older packages:

```text
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest
python -m scripts.verify_integration
```

Record subsequent results separately, including the interpreter,
dependency install outcome and applied revisions. The last command still requires
the dedicated localhost MySQL test account described below.

## Database-Free Checks

```text
python -m pytest
python -m unittest discover -s tests -p test_security_boundaries.py -v
python -m unittest discover -s tests -p test_static_assets.py -v
```

The boundary test module loads the real access/auth helpers with isolated synthetic
settings and mocked account lookups. It does not load `.env`, use real credentials
or open MySQL connections. It covers roles, agency/booking ownership, token
principal resolution and safe legacy maintenance defaults. These are focused
helper tests, not a substitute for HTTP integration tests.

Static tests use Python's standard library to inspect real HTML asset references,
portal/simulator contracts and Python helper syntax. Node's `--check` parses
external/inline JavaScript without executing it. If Node is absent, that syntax
check is skipped; install Node to include it. Syntax success does not verify DOM
behavior, accessibility, screenshots or WebGL rendering. Legacy non-UTF-8 page text
is tolerated for parsing and is not certified by this check.

## Disposable MySQL API Check

```text
python -m scripts.verify_integration
```

The script reads configured `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, but
requires `localhost`, `127.0.0.1` or `::1`; remote hosts are refused. Use a dedicated
local test account allowed to create/drop databases. Do not tunnel or proxy a
production server to localhost. It creates a random `lpg_test_...` database, switches
the app to that database and sandbox mode, applies migrations, and tests the FastAPI
app with `TestClient`. Its `finally` block drops that specific generated database.
No external gateway or real customer money is used.

If the process is forcibly killed, cleanup may not run. Verify the exact abandoned
database belongs to that test run before removing it; never use a wildcard drop.

The integration script checks:

- Initial migration and no-op reapplication, process health and unauthenticated denial.
- Consumer registration, KYC pending submission and administrator review.
- Private-photo upload/listing, owner and authorized administrator download with
  `Cache-Control: no-store`, and other-owner/other-agency administrator denial.
- Pending-agent denial, explicit approval and availability.
- Stock intake, idempotent sandbox settlement and wallet/bookings/invoice integration.
- Booking replay, ownership/cross-agency denial and operational allocation.
- Simulation leaves live stock unchanged; the simulation engine itself is DB-free.
- Assignment, agent acceptance, rejection of dispatch before consumer approval,
  consumer approval, OTP completion and repeated-proof rejection.
- Scoped read-only delivery-confirmation audit without OTP, QR, nonce or hash fields.
- Private invoice PDFs, support resolution, notifications and operational read models.
- Repeated cancellation without duplicate refund credit and concurrent wallet debits.

The completed end-to-end run passed all 16 groups on disposable local MySQL,
including migration through `v005_documents` and no-op reapplication. It used a
temporary private-upload directory, not customer photos. **No production migrations
were applied.** New assertions for 413 above a declared 5 MiB upload request and
411 without numeric `Content-Length`, plus current-login form activation checks,
passed in the final non-serve rerun on 16 October 2026. Normal cleanup also removed
that run's exact generated database and private test photos. Production records
were never used for these checks.

## Actual Browser Checks

These checks used the running application and synthetic database records, not
mock API responses:

- Landing screenshots were inspected at desktop **1265 x 712** and mobile
  **375 x 811**. The canvas was nonblank and moving; captured color standard-deviation
  values were **49.5, 49.9, 36.3**. The public network remains illustrative, not live
  operational tracking. Facility selection was exercised and changed the selected
  facility information; desktop/mobile rendering remained nonblank and animated.
- Consumer sign-in succeeded and loaded synthetic records from the application.
  At mobile width 375, `scrollWidth=375` and `clientWidth=375`: no horizontal overflow
  in the inspected view.
- Algorithm Lab accepted a custom **five-cylinder** booking through Add, and
  Compare ran successfully against the actual simulation API. The inspected dataset
  contained domestic demand 5 and commercial demand 6 against supply 9, with both
  partial-allocation options enabled. FCFS allocated 3 domestic/6 commercial;
  Smart allocated 5 domestic/4 commercial. Both allocated 9 cylinders at **100%**
  utilization. This is a priority-distribution difference, not a universal win.

Captured evidence: [landing desktop](screenshots/landing-desktop.jpg) and
[Algorithm Lab comparison](screenshots/algorithm-lab.jpg). The public network is
illustrative and the Lab records are synthetic.

Additional frontend contract/mock-UI checks are separate from these real-browser
results. The optional Playwright mock-browser fixture was skipped in the full
suite; that skip does not mean the actual browser checks above were omitted.
These observations cover the inspected views, not every device or interaction.

Rebuilt frontend assets have the `?v=20261209-v2` query version to avoid
reusing old asset URLs under strict `script-src 'self'` CSP. Middleware sends `no-cache` for HTML/JavaScript/CSS unless
the request is authenticated, when `no-store` takes precedence. These are current
source contracts, not a claim that a hosted CDN has been validated. Confirm the
active HTML/asset version when reproducing browser checks.

## Disposable Preview

```text
python -m scripts.verify_integration --serve
```

After successful checks, this keeps the same test database and a local preview at
`http://127.0.0.1:8051` until Ctrl+C. Test-only account details appear in its console;
they are not deployed credentials. The database is removed when normal shutdown
reaches the script's cleanup block. Never expose this preview publicly.

## Remaining Verification

The script does not establish external Razorpay test Checkout/webhooks/refunds,
SMTP deliverability, tax/legal compliance, persistent private-photo deployment, recovery
from every legacy schema variant, or live-provider readiness. It is not a load test
or proof of every concurrent inventory transition. Test those separately in staging
with approved fixtures, browser/device checks, a restored migration rehearsal and
a verified backup/restore process before deployment.

Document router registration is confirmed in source and the real disposable API
run covers upload/listing/download and scope, rather than only mocked frontend
responses. The completed full suite includes the focused document tests. The new
request-size assertions (411 for absent/invalid length, 413 above a declared 5 MiB
request), together with the current-login page activation assertions, still require
their final non-serve MySQL rerun. Keep the actual 4 MiB
photo bound, corrupt/unsupported images, public-path rejection and integrity
coverage in future regression runs. Do not infer every adversarial case passed
from the 16 API groups. Use temporary storage, never production documents.
Restart persistence, paired DB/file restoration, retention and access review still
need deployment-specific validation. See [Private Documents](PRIVATE_DOCUMENTS.md).
