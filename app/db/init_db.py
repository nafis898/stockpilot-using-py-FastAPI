import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import Role, User
from app.services.auth_service import create_user

logger = logging.getLogger(__name__)


def seed_first_admin() -> None:
    """Create the first admin from env vars if no admin exists (idempotent)."""
    settings = get_settings()
    if not (settings.first_admin_email and settings.first_admin_password):
        return
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.role == Role.admin).limit(1)):
            return
        create_user(
            db,
            email=settings.first_admin_email,
            full_name="Administrator",
            password=settings.first_admin_password,
            role=Role.admin,
        )
        logger.info("Seeded first admin: %s", settings.first_admin_email)
