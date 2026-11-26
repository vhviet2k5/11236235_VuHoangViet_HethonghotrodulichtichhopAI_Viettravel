"""Operator-only role management from the server console."""

from __future__ import annotations

import argparse

from viettravel.auth.service import AuthError, set_admin


def main() -> None:
    parser = argparse.ArgumentParser(description="Grant or revoke VietTravel admin access")
    parser.add_argument("action", choices=("grant", "revoke"))
    parser.add_argument("email", help="Email of an already registered account")
    args = parser.parse_args()
    try:
        user = set_admin(args.email, args.action == "grant")
    except AuthError as exc:
        parser.exit(1, f"{exc.message}\n")
    print(f"{user.email}: {'admin' if user.is_admin else 'regular user'}")


if __name__ == "__main__":
    main()
