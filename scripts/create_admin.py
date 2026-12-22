"""Run from repository root: python -m scripts.create_admin"""

from getpass import getpass

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models import User
from app.repositories.users import by_email
from app.schemas.auth import Signup


def main() -> None:
    data = Signup(email=input("Admin email: "), full_name=input("Full name: "),
                  password=getpass("Password (at least 10 characters): "))
    with get_session_factory()() as db:
        if by_email(db, str(data.email)):
            raise SystemExit("Account already exists; refusing implicit privilege escalation")
        db.add(User(email=str(data.email).lower(), full_name=data.full_name,
                    password_hash=hash_password(data.password), role="ADMIN"))
        db.commit()
    print("Administrator created")


if __name__ == "__main__":
    main()
