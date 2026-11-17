import os
from getpass import getpass
from uuid import uuid4

import psycopg

from backend.security import HASHER


def main():
    login = input("Login: ").strip().lower()
    display_name = input("Display name: ").strip()
    password = getpass()
    if (
        not 1 <= len(login) <= 100
        or not 1 <= len(display_name) <= 100
        or not 12 <= len(password) <= 256
    ):
        raise SystemExit("Invalid login, display name or password length")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute(
            "INSERT INTO admins(id,login,password_hash,display_name) VALUES (%s,%s,%s,%s)",
            (uuid4(), login, HASHER.hash(password), display_name),
        )


if __name__ == "__main__":
    main()
