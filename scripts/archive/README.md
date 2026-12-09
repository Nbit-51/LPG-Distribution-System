# Historical Patch Archive

Never run these files in production. They are retained only for historical
reference, not as migrations, deployment steps, or supported maintenance tools.

The root `fix*.py`, `_fix.py`, `check_dash.py`, and `patch_allocation.py` files
were one-off source replacements or diagnostics. Their `.txt` suffix is
intentional: some contain incomplete Python or patches that would remove current
security controls if replayed. Do not rename and execute them.

The archived HTML files are unreferenced duplicate pages, not supported portals.
`/allocation-lab` redirects to the single supported `/simulator-page` workspace.
Login assets and the agency/QR compatibility imports remain in place.

Migration history and `demo_seed.py` remain outside this archive. Use only the
documented migration workflow for schema changes. `demo_seed.py` requires an
explicit disposable-database opt-in; it is never a production cleanup tool.

Supported root maintenance tools are dry-run by default:

- `cleanup_bad_delivery_agents.py --agent-id ID` previews exact accounts and
  refuses accounts with unfinished deliveries. `--apply` only deactivates those
  accounts; it never deletes bookings, assignments, or agents.
- `reset_pw.py --kind admin|consumer|agent --account-id ID` previews one account.
  `--apply` prompts twice with `getpass`, validates password strength, updates
  just that account, and invalidates previously issued tokens.

Do not put credentials, password hashes, or customer data in this archive.
