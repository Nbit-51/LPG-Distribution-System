"""Provision a single administrator explicitly; passwords never enter argv or logs."""
import argparse
from getpass import getpass
from app.auth.service import register_admin, validate_password_strength


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username",required=True)
    parser.add_argument("--name",required=True)
    parser.add_argument("--email",required=True)
    parser.add_argument("--role",choices=["superadmin","agency_admin","viewer"],default="superadmin")
    parser.add_argument("--agency",type=int)
    args=parser.parse_args()
    if args.role=="agency_admin" and not args.agency:
        parser.error("Agency administrators require --agency.")
    password=getpass("New password: ")
    validate_password_strength(password)
    if password!=getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    user=register_admin(args.username,password,args.name,args.email,args.role,args.agency)
    print(f"Created administrator #{user['admin_id']} ({user['username']}).")


if __name__=="__main__":
    main()
