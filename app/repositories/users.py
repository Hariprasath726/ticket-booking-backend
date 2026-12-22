from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import User


def by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
