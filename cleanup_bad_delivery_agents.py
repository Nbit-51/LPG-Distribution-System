"""Preview exact agent IDs; opt in to deactivation, never deletion or reassignment."""

import argparse


def positive_id(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("Agent ID must be positive.")
    return number


def cleanup(agent_ids, apply=False):
    ids = tuple(sorted(set(agent_ids)))
    if not ids or any(not isinstance(value, int) or value <= 0 for value in ids):
        raise ValueError("Provide exact positive agent IDs; wildcard cleanup is not supported.")

    from app.database import transaction

    placeholders = ",".join(["%s"] * len(ids))
    with transaction() as connection:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(
                f"SELECT agent_id,is_active FROM delivery_agents WHERE agent_id IN ({placeholders}) FOR UPDATE", ids)
            rows = cursor.fetchall()
            if {row["agent_id"] for row in rows} != set(ids):
                raise ValueError("One or more target agents do not exist; nothing changed.")
            cursor.execute(
                f"SELECT booking_id FROM bookings WHERE agent_id IN ({placeholders}) "
                "AND status NOT IN ('delivered','cancelled') LIMIT 1", ids)
            if cursor.fetchone():
                raise ValueError("Target has an unfinished booking. Resolve it through dispatch first.")
            cursor.execute(
                f"SELECT assignment_id FROM delivery_assignments WHERE agent_id IN ({placeholders}) "
                "AND state NOT IN ('delivered','cancelled','rejected','reassigned') LIMIT 1", ids)
            if cursor.fetchone():
                raise ValueError("Target has an unfinished assignment. Resolve it through dispatch first.")
            if not apply:
                print(f"DRY RUN: would deactivate exact agent IDs {ids}. No records changed.")
                return
            cursor.execute(
                f"UPDATE delivery_agents SET is_active=FALSE,availability=FALSE WHERE agent_id IN ({placeholders})", ids)
        finally:
            cursor.close()
    print(f"Deactivated exact agent IDs {ids}. Bookings and assignment history were preserved.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-id", type=positive_id, action="append", required=True,
                        help="Exact target ID; repeat for multiple agents.")
    parser.add_argument("--apply", action="store_true", help="Deactivate the explicit targets after safety checks.")
    args = parser.parse_args(argv)
    try:
        cleanup(args.agent_id, args.apply)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
