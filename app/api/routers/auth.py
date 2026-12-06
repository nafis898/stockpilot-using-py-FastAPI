from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import AdminOnly, CurrentUser, DbSession, Paginated
from app.core.security import create_access_token
from app.models import Role, User
from app.schemas.common import Page
from app.schemas.user import AdminUserCreate, Token, UserCreate, UserOut
from app.services import auth_service
from sqlalchemy import func, select

router = APIRouter(tags=["auth & users"])


@router.post("/auth/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: UserCreate, db: DbSession):
    """Public self-registration. Always creates a `cashier` (least privilege)."""
    return auth_service.create_user(
        db, email=data.email, full_name=data.full_name, password=data.password, role=Role.cashier
    )


@router.post("/auth/login", response_model=Token)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    user = auth_service.authenticate(db, form.username, form.password)
    return Token(access_token=create_access_token(str(user.id)))


@router.get("/users/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def admin_create_user(data: AdminUserCreate, db: DbSession, _: AdminOnly):
    return auth_service.create_user(
        db, email=data.email, full_name=data.full_name, password=data.password, role=data.role
    )


@router.get("/users", response_model=Page[UserOut])
def list_users(db: DbSession, _: AdminOnly, page: Paginated):
    total = db.scalar(select(func.count(User.id))) or 0
    items = db.scalars(select(User).order_by(User.id).limit(page.limit).offset(page.offset)).all()
    return Page(items=list(items), total=total, limit=page.limit, offset=page.offset)
