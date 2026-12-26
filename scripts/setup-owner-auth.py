#!/usr/bin/env python3
"""Configure the single owner on the hosting machine without exposing passwords."""
import argparse
import getpass
import os
from pathlib import Path
import secrets
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.core.owner_password import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--rotate", action="store_true", help="Replace the existing password and invalidate sessions")
    args = parser.parse_args()
    path = ROOT / ".env"
    source = path if path.exists() else ROOT / ".env.hosted.example"
    lines = source.read_text().splitlines()
    values = dict(line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))
    if values.get("OWNER_PASSWORD_HASH") and not args.rotate:
        sys.exit("Owner password already configured. Use --rotate to change it.")
    password = getpass.getpass("Choose owner password (at least 12 characters): ")
    if len(password) < 12 or len(password) > 1024:
        sys.exit("Use a password between 12 and 1024 characters.")
    if password != getpass.getpass("Confirm owner password: "):
        sys.exit("Passwords do not match.")
    updates = {"TERMINAL_AUTH_MODE": "local", "OWNER_EMAIL": args.email.strip().lower(),
               "OWNER_PASSWORD_HASH": hash_password(password), "OWNER_SESSION_SECRET": secrets.token_urlsafe(48)}
    result = []
    for line in lines:
        key = line.split("=", 1)[0] if "=" in line else ""
        if key in updates:
            result.append(f"{key}={updates.pop(key)}")
        else:
            result.append(line)
    result.extend(f"{key}={value}" for key, value in updates.items())
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT, delete=False) as output:
        output.write("\n".join(result) + "\n")
    os.chmod(output.name, 0o600)
    os.replace(output.name, path)
    print("Owner login configured. The password has been hashed and saved privately in .env.")


if __name__ == "__main__":
    main()
