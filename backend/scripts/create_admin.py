"""
Explicit non-interactive user/admin provisioning CLI for staging and production.
In staging/production, default demo accounts are never auto-seeded; run this tool
with explicit email, role, and password environment variable or argument.

Usage:
  ADMIN_PASSWORD='...' python scripts/create_admin.py --email ops@example.com --role admin --name "Ops Admin"
"""
import argparse
import os
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.spatial import User


def main() -> int:
    parser = argparse.ArgumentParser(description="Create or update a GeoTwin user account")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", default="admin", choices=["viewer", "analyst", "admin"])
    parser.add_argument("--org", default="GeoTwin Operations")
    args = parser.parse_args()

    password = os.environ.get("ADMIN_PASSWORD", "").strip()
    if len(password) < 12:
        print("Error: Set ADMIN_PASSWORD environment variable (min 12 chars).", file=sys.stderr)
        return 1

    email = args.email.strip().lower()
    with SessionLocal() as db:
        existing = db.execute(select(User).where(User.email == email)).scalars().first()
        if existing:
            existing.full_name = args.name.strip()
            existing.role = args.role
            existing.organization = args.org
            existing.password_hash = hash_password(password)
            existing.is_active = True
            db.commit()
            print(f"Updated user {email} (role={args.role})")
        else:
            user = User(
                email=email,
                full_name=args.name.strip(),
                organization=args.org,
                role=args.role,
                password_hash=hash_password(password),
                is_active=True,
            )
            db.add(user)
            db.commit()
            print(f"Created user {email} (role={args.role})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
