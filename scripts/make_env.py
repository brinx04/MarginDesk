"""Create .env from .env.example with random passwords. Never overwrites one.

    python scripts/make_env.py
    python scripts/make_env.py --demo your-name.duckdns.org   # a public demo server

With Docker the result works as it is. With your own MySQL, open .env afterwards
and set DB_ADMIN_USER and DB_ADMIN_PASSWORD to your administrator's.
"""

import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def for_demo(lines, domain):
    """The settings of docs/05-deploy.md: public, behind Caddy, reset every hour."""
    on = ("DEMO_LOGIN=", "COOKIE_SECURE=", "TRUST_PROXY=")
    lines = [line.replace("=0", "=1") if line.startswith(on) else line for line in lines]
    return [*lines, "", f"DOMAIN={domain}", "COMPOSE_PROFILES=demo,https"]


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demo", metavar="DOMAIN")
    args = parser.parse_args()
    if args.demo and not re.fullmatch(r"[A-Za-z0-9.-]+", args.demo):
        sys.exit("Give the bare name, such as your-name.duckdns.org")
    target = ROOT / ".env"
    if target.exists():
        sys.exit(".env already exists; left as it is.")
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    filled = [line.replace("CHANGE-ME", secrets.token_hex(24))
              if not line.startswith("#") else line for line in lines]
    if args.demo:
        filled = for_demo(filled, args.demo)
    target.touch(mode=0o600)
    target.write_text("\n".join(filled) + "\n", encoding="utf-8")
    print("Wrote .env with new random passwords.")


if __name__ == "__main__":
    main()
