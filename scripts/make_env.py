"""Create .env from .env.example with random passwords. Never overwrites one.

    python scripts/make_env.py

With Docker the result works as it is. With your own MySQL, open .env afterwards
and set DB_ADMIN_USER and DB_ADMIN_PASSWORD to your administrator's.
"""

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    target = ROOT / ".env"
    if target.exists():
        sys.exit(".env already exists; left as it is.")
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    filled = [line.replace("CHANGE-ME", secrets.token_hex(24))
              if not line.startswith("#") else line for line in lines]
    target.touch(mode=0o600)
    target.write_text("\n".join(filled) + "\n", encoding="utf-8")
    print("Wrote .env with new random passwords.")


if __name__ == "__main__":
    main()
