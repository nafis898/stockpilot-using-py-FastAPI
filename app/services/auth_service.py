from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AuthenticationError, ConflictError
from app.core.security import hash_password, verify_password
from app.models import Role, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def create_user(db: Session, *, email: str, full_name: str, password: str, role: Role) -> User:
    if get_user_by_email(db, email):
        raise ConflictError("A user with this email already exists")
    user = User(
        email=email.lower(),
        full_name=full_name,
        hashed_password=hash_password(password),
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = get_user_by_email(db, email)
    # Same error for unknown user / wrong password / inactive: no account enumeration.
    if not user or not user.is_active or not verify_password(password, user.hashed_password):
        raise AuthenticationError("Incorrect email or password")
    return user
