"""Database & privacy management CLI: setup-db, seed, new-key."""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import case_store, crypto, db, order_service, user_service


def seed_all() -> tuple[list[dict], list[dict], list[dict]]:
    """Idempotently seed starter users, orders, and cases into PostgreSQL."""
    db.apply_schema()
    orders = order_service.ensure_seed_orders()
    users = user_service.ensure_seed_users()
    cases = case_store.ensure_seed_cases()
    return users, orders, cases


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Manage PostgreSQL setup, encryption keys, and seed data."
    )
    parser.add_argument(
        "command",
        choices=("new-key", "setup-db", "seed"),
        help="Action to execute.",
    )
    parser.add_argument("--admin-user", help="Optional PostgreSQL superuser for setup-db.")
    parser.add_argument(
        "--admin-password", help="Optional PostgreSQL superuser password for setup-db."
    )
    args = parser.parse_args()

    if args.command == "new-key":
        print(crypto.generate_privacy_key())
        return

    if args.command == "setup-db":
        db.ensure_database(
            admin_user=args.admin_user, admin_password=args.admin_password
        )
        print("PostgreSQL database and schema are ready.")
        return

    if args.command == "seed":
        users, orders, cases = seed_all()
        customers = [u for u in users if u.get("role") == "customer"]
        staff = [u for u in users if u.get("role") == "emp"]
        print(
            f"Seeded PostgreSQL: {len(customers)} customer(s), {len(staff)} staff, "
            f"{len(orders)} order(s), {len(cases)} case(s)."
        )
        print(f"Password for all test accounts: {user_service.DEMO_PASSWORD}")
        for u in customers:
            print(f"  [customer] {u['email']} ({u['user_id']})")
        for u in staff:
            print(f"  [staff]    {u['email']} ({u['user_id']})")


if __name__ == "__main__":
    main()
