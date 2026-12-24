"""Invite people to the trial from the command line.

    python -m jobs.pilot invite someone@example.com [--role rater]
    python -m jobs.pilot remove someone@example.com
    python -m jobs.pilot list

Nothing is emailed. Tell the person the website address yourself, and that they
must sign in with exactly the address you invited.
"""
from __future__ import annotations

import argparse

from dotenv import load_dotenv

load_dotenv()

import access  # noqa: E402
from db import PilotMember, init_db, session_scope  # noqa: E402


def main() -> None:
    from fastapi import HTTPException
    from pydantic import ValidationError

    from routes.pilot import Invitation, invite, revoke

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("invite")
    add.add_argument("email")
    add.add_argument("--role", choices=access.ROLES, default="participant")
    sub.add_parser("remove").add_argument("email")
    sub.add_parser("list")
    args = parser.parse_args()
    init_db()
    with session_scope() as db:
        if args.command == "list":
            print(f"Access: {access.describe()}")
            for m in db.query(PilotMember).order_by(PilotMember.created_at).all():
                state = "removed" if m.revoked_at else "joined" if m.joined_at else "invited"
                print(f"  {m.email:<40}{m.role:<13}{state}")
            return
        try:
            body = Invitation(email=args.email, role=getattr(args, "role", "participant"))
            if args.command == "invite":
                invite(db, body.email, body.role, "command line")
                print(f"{body.email} is invited as {body.role}.")
            else:
                print("Removed." if revoke(db, body.email) else "That person is not in the trial.")
        except ValidationError:
            raise SystemExit("That is not an email address.")
        except HTTPException as err:
            raise SystemExit(err.detail)


if __name__ == "__main__":
    main()
