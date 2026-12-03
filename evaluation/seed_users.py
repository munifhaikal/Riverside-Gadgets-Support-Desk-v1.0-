"""Idempotent seed command creating test customer, staff, order, and case records in PostgreSQL."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import manage, user_service


def main() -> None:
    users, orders, cases = manage.seed_all()
    customers = [u for u in users if u.get("role") == "customer"]
    staff = [u for u in users if u.get("role") == "emp"]

    print(
        f"Seeded {len(customers)} customer account(s), {len(staff)} staff account(s), "
        f"{len(orders)} order(s), and {len(cases)} case(s) in PostgreSQL."
    )
    print(f"Password for all test accounts: {user_service.DEMO_PASSWORD}")
    for u in customers:
        print(f"  [customer] {u['email']} ({u['user_id']})")
    for u in staff:
        print(f"  [staff]    {u['email']} ({u['user_id']})")
    print(
        "WARNING: Test accounts are for local evaluation only — remove before production deployment."
    )


if __name__ == "__main__":
    main()
