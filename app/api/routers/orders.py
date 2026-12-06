from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, status

from app.api.deps import CurrentUser, DbSession, ManagerUp, Paginated
from app.models import OrderStatus
from app.schemas.common import Page
from app.schemas.order import OrderCreate, OrderOut, SalesSummary
from app.services import order_service as svc

router = APIRouter(tags=["orders & reports"])


@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    data: OrderCreate, db: DbSession, user: CurrentUser, background: BackgroundTasks
):
    order, low_stock = svc.create_order(db, user, data)
    if low_stock:
        background.add_task(svc.log_low_stock, [(p.sku, p.stock_quantity) for p in low_stock])
    return order


@router.get("/orders", response_model=Page[OrderOut])
def list_orders(
    db: DbSession, user: CurrentUser, page: Paginated, status: OrderStatus | None = None
):
    items, total = svc.list_orders(db, user, status=status, limit=page.limit, offset=page.offset)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: DbSession, user: CurrentUser):
    return svc.get_order_for_user(db, order_id, user)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
def cancel_order(order_id: int, db: DbSession, user: ManagerUp):
    return svc.cancel_order(db, order_id, user)


@router.get("/reports/sales-summary", response_model=SalesSummary)
def sales_summary(
    db: DbSession,
    _: ManagerUp,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    return svc.sales_summary(db, date_from, date_to)
