from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, ManagerUp, Paginated
from app.schemas.common import Page
from app.schemas.inventory import (
    CategoryCreate,
    CategoryOut,
    ProductCreate,
    ProductOut,
    ProductUpdate,
    RestockRequest,
)
from app.services import inventory_service as svc

router = APIRouter(tags=["inventory"])


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(data: CategoryCreate, db: DbSession, _: ManagerUp):
    return svc.create_category(db, data)


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: DbSession, _: CurrentUser):
    return svc.list_categories(db)


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(data: ProductCreate, db: DbSession, user: ManagerUp):
    return svc.create_product(db, data, user)


@router.get("/products", response_model=Page[ProductOut])
def list_products(
    db: DbSession,
    _: CurrentUser,
    page: Paginated,
    q: Annotated[str | None, Query(max_length=100, description="Search name or SKU")] = None,
    category_id: int | None = None,
    low_stock_below: Annotated[int | None, Query(ge=0)] = None,
    include_inactive: bool = False,
):
    items, total = svc.list_products(
        db,
        q=q,
        category_id=category_id,
        low_stock_below=low_stock_below,
        include_inactive=include_inactive,
        limit=page.limit,
        offset=page.offset,
    )
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: DbSession, _: CurrentUser):
    return svc.get_product(db, product_id)


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(product_id: int, data: ProductUpdate, db: DbSession, _: ManagerUp):
    return svc.update_product(db, product_id, data)


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_product(product_id: int, db: DbSession, _: ManagerUp):
    svc.deactivate_product(db, product_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/products/{product_id}/restock", response_model=ProductOut)
def restock_product(product_id: int, data: RestockRequest, db: DbSession, user: ManagerUp):
    return svc.restock(db, product_id, data.quantity, user)
