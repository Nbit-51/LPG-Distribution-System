"""Preview or reset one explicitly selected account. Never accepts a password flag."""

import argparse
from getpass import getpass


ACCOUNTS = {
    "admin": ("admins", "admin_id"),
    "consumer": ("consumers", "consumer_id"),
    "agent": ("delivery_agents", "agent_id"),
}


def positive_id(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("Account ID must be positive.")
    return number


def reset_password(kind, account_id, apply=False):
    if kind not in ACCOUNTS or not isinstance(account_id, int) or account_id <= 0:
        raise ValueError("Select one valid account kind and positive account ID.")

    from app.database import transaction

    table, key = ACCOUNTS[kind]
    with transaction() as connection:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(f"SELECT {key},is_active FROM {table} WHERE {key}=%s FOR UPDATE", (account_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError("Account not found; nothing changed.")
            if not row["is_active"]:
                raise ValueError("Account is inactive; use the approval/reactivation workflow.")
            if not apply:
                print(f"DRY RUN: would reset {kind} account #{account_id}. Use --apply to prompt for a password.")
                return

            from app.auth.service import hash_password, validate_password_strength

            password = getpass("New password: ")
            confirmation = getpass("Confirm new password: ")
            if password != confirmation:
                raise ValueError("Passwords do not match; nothing changed.")
            if len(password.encode("utf-8")) > 72:
                raise ValueError("Password exceeds bcrypt's 72-byte limit; nothing changed.")
            validate_password_strength(password)
            cursor.execute(
                f"UPDATE {table} SET password_hash=%s,password_changed_at=UTC_TIMESTAMP() WHERE {key}=%s AND is_active=TRUE",
                (hash_password(password), account_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("Account changed concurrently; reset was rolled back.")
        finally:
            cursor.close()
    print(f"Password reset for {kind} account #{account_id}. No other account was changed.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=ACCOUNTS, required=True)
    parser.add_argument("--account-id", type=positive_id, required=True)
    parser.add_argument("--apply", action="store_true", help="Prompt for a password and update this account only.")
    args = parser.parse_args(argv)
    try:
        reset_password(args.kind, args.account_id, args.apply)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
