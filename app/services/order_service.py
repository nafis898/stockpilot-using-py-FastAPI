import logging
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.exceptions import ConflictError, InsufficientStockError, NotFoundError
from app.models import (
    MovementReason,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    Role,
    StockMovement,
    User,
)
from app.schemas.order import OrderCreate, SalesSummary, TopProduct

logger = logging.getLogger(__name__)
CENT = Decimal("0.01")


def _lock_products(db: Session, ids: list[int]) -> dict[int, Product]:
    """SELECT ... FOR UPDATE in a fixed (sorted) order -> no deadlocks between concurrent orders."""
    stmt = select(Product).where(Product.id.in_(ids)).order_by(Product.id).with_for_update()
    return {p.id: p for p in db.scalars(stmt)}


def create_order(db: Session, cashier: User, payload: OrderCreate) -> tuple[Order, list[Product]]:
    """Create an order atomically: validate, decrement stock, write audit rows, all or nothing."""
    quantities: dict[int, int] = defaultdict(int)
    for item in payload.items:  # merge duplicate lines for the same product
        quantities[item.product_id] += item.quantity
    ids = sorted(quantities)

    try:
        products = _lock_products(db, ids)
        missing = [i for i in ids if i not in products or not products[i].is_active]
        if missing:
            raise NotFoundError(f"Products not found or inactive: {missing}")

        order = Order(cashier_id=cashier.id, status=OrderStatus.completed, total_amount=Decimal(0))
        db.add(order)
        db.flush()  # need order.id for the audit rows

        total = Decimal(0)
        for pid in ids:
            product, qty = products[pid], quantities[pid]
            if product.stock_quantity < qty:
                raise InsufficientStockError(
                    f"Insufficient stock for '{product.sku}': "
                    f"requested {qty}, available {product.stock_quantity}"
                )
            product.stock_quantity -= qty
            line_total = (product.price * qty).quantize(CENT)
            order.items.append(
                OrderItem(
                    product_id=pid, quantity=qty, unit_price=product.price, line_total=line_total
                )
            )
            db.add(
                StockMovement(
                    product_id=pid,
                    change=-qty,
                    reason=MovementReason.sale,
                    order_id=order.id,
                    created_by=cashier.id,
                )
            )
            total += line_total

        order.total_amount = total
        db.commit()
    except Exception:
        db.rollback()
        raise

    threshold = get_settings().low_stock_threshold
    low_stock = [p for p in products.values() if p.stock_quantity <= threshold]
    return get_order(db, order.id), low_stock


def log_low_stock(products: list[tuple[str, int]]) -> None:
    """Runs as a FastAPI background task, after the response is sent."""
    for sku, qty in products:
        logger.warning("LOW STOCK: sku=%s remaining=%s", sku, qty)


def get_order(db: Session, order_id: int) -> Order:
    order = db.scalar(
        select(Order).where(Order.id == order_id).options(selectinload(Order.items))
    )
    if order is None:
        raise NotFoundError(f"Order {order_id} not found")
    return order


def get_order_for_user(db: Session, order_id: int, user: User) -> Order:
    order = get_order(db, order_id)
    # Cashiers may only see their own orders; report as 404 to avoid leaking existence.
    if user.role == Role.cashier and order.cashier_id != user.id:
        raise NotFoundError(f"Order {order_id} not found")
    return order


def list_orders(
    db: Session, user: User, *, status: OrderStatus | None, limit: int, offset: int
) -> tuple[list[Order], int]:
    stmt = select(Order)
    if user.role == Role.cashier:
        stmt = stmt.where(Order.cashier_id == user.id)
    if status:
        stmt = stmt.where(Order.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.options(selectinload(Order.items))
        .order_by(desc(Order.id))
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def cancel_order(db: Session, order_id: int, actor: User) -> Order:
    try:
        order = db.scalar(
            select(Order)
            .where(Order.id == order_id)
            .options(selectinload(Order.items))
            .with_for_update()
        )
        if order is None:
            raise NotFoundError(f"Order {order_id} not found")
        if order.status == OrderStatus.cancelled:
            raise ConflictError("Order is already cancelled")

        qty_by_product = {item.product_id: item.quantity for item in order.items}
        products = _lock_products(db, sorted(qty_by_product))
        for pid, qty in qty_by_product.items():
            products[pid].stock_quantity += qty
            db.add(
                StockMovement(
                    product_id=pid,
                    change=qty,
                    reason=MovementReason.cancellation,
                    order_id=order.id,
                    created_by=actor.id,
                )
            )
        order.status = OrderStatus.cancelled
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_order(db, order_id)


def sales_summary(
    db: Session, date_from: datetime | None, date_to: datetime | None, top_n: int = 5
) -> SalesSummary:
    conditions = [Order.status == OrderStatus.completed]
    if date_from:
        conditions.append(Order.created_at >= date_from)
    if date_to:
        conditions.append(Order.created_at <= date_to)

    count, revenue = db.execute(
        select(func.count(Order.id), func.coalesce(func.sum(Order.total_amount), 0)).where(
            *conditions
        )
    ).one()

    units = func.sum(OrderItem.quantity).label("units")
    rev = func.sum(OrderItem.line_total).label("revenue")
    rows = db.execute(
        select(OrderItem.product_id, Product.name, units, rev)
        .join(Order, Order.id == OrderItem.order_id)
        .join(Product, Product.id == OrderItem.product_id)
        .where(*conditions)
        .group_by(OrderItem.product_id, Product.name)
        .order_by(desc("revenue"))
        .limit(top_n)
    ).all()

    return SalesSummary(
        orders_count=count,
        total_revenue=Decimal(revenue),
        top_products=[
            TopProduct(product_id=r[0], name=r[1], units_sold=int(r[2]), revenue=Decimal(r[3]))
            for r in rows
        ],
    )
