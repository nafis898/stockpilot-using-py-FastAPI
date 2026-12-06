from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models import Category, MovementReason, Product, StockMovement, User
from app.schemas.inventory import CategoryCreate, ProductCreate, ProductUpdate


def create_category(db: Session, data: CategoryCreate) -> Category:
    category = Category(name=data.name.strip())
    db.add(category)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("Category already exists") from None
    db.refresh(category)
    return category


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)))


def _ensure_category(db: Session, category_id: int | None) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise NotFoundError(f"Category {category_id} not found")


def create_product(db: Session, data: ProductCreate, actor: User) -> Product:
    _ensure_category(db, data.category_id)
    product = Product(**data.model_dump())
    db.add(product)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError(f"SKU '{data.sku}' already exists") from None
    if product.stock_quantity:
        db.add(
            StockMovement(
                product_id=product.id,
                change=product.stock_quantity,
                reason=MovementReason.initial,
                created_by=actor.id,
            )
        )
    db.commit()
    db.refresh(product)
    return product


def get_product(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise NotFoundError(f"Product {product_id} not found")
    return product


def list_products(
    db: Session,
    *,
    q: str | None,
    category_id: int | None,
    low_stock_below: int | None,
    include_inactive: bool,
    limit: int,
    offset: int,
) -> tuple[list[Product], int]:
    stmt = select(Product)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(Product.name).like(like) | func.lower(Product.sku).like(like))
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    if low_stock_below is not None:
        stmt = stmt.where(Product.stock_quantity <= low_stock_below)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = db.scalars(stmt.order_by(Product.id).limit(limit).offset(offset)).all()
    return list(items), total


def update_product(db: Session, product_id: int, data: ProductUpdate) -> Product:
    product = get_product(db, product_id)
    changes = data.model_dump(exclude_unset=True)
    if "category_id" in changes:
        _ensure_category(db, changes["category_id"])
    for field, value in changes.items():
        setattr(product, field, value)
    db.commit()
    db.refresh(product)
    return product


def deactivate_product(db: Session, product_id: int) -> None:
    """Soft delete: order history keeps pointing at a real row."""
    product = get_product(db, product_id)
    product.is_active = False
    db.commit()


def restock(db: Session, product_id: int, quantity: int, actor: User) -> Product:
    # Row lock so concurrent restocks/sales can't lose updates.
    product = db.scalar(select(Product).where(Product.id == product_id).with_for_update())
    if product is None:
        raise NotFoundError(f"Product {product_id} not found")
    product.stock_quantity += quantity
    db.add(
        StockMovement(
            product_id=product.id,
            change=quantity,
            reason=MovementReason.restock,
            created_by=actor.id,
        )
    )
    db.commit()
    db.refresh(product)
    return product
