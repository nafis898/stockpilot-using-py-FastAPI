import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import MovementReason, StockMovement
from tests.conftest import IS_POSTGRES


def stock_of(client, headers, pid):
    return client.get(f"/products/{pid}", headers=headers).json()["stock_quantity"]


def test_order_happy_path_totals_and_stock(client, cashier_h, make_product):
    a = make_product(sku="A", price="2.50", stock=10)
    b = make_product(sku="B", price="19.99", stock=4)
    r = client.post(
        "/orders",
        json={"items": [{"product_id": a["id"], "quantity": 3}, {"product_id": b["id"], "quantity": 2}]},
        headers=cashier_h,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "completed"
    assert body["total_amount"] == "47.48"  # 3*2.50 + 2*19.99
    assert len(body["items"]) == 2
    assert stock_of(client, cashier_h, a["id"]) == 7
    assert stock_of(client, cashier_h, b["id"]) == 2


def test_duplicate_lines_are_merged(client, cashier_h, make_product):
    p = make_product(sku="D", price="1.00", stock=5)
    r = client.post(
        "/orders",
        json={"items": [{"product_id": p["id"], "quantity": 2}, {"product_id": p["id"], "quantity": 2}]},
        headers=cashier_h,
    )
    assert r.status_code == 201
    assert len(r.json()["items"]) == 1 and r.json()["items"][0]["quantity"] == 4
    assert stock_of(client, cashier_h, p["id"]) == 1


def test_insufficient_stock_is_atomic(client, cashier_h, make_product):
    ok = make_product(sku="OK", stock=10)
    short = make_product(sku="SHORT", stock=1)
    r = client.post(
        "/orders",
        json={"items": [{"product_id": ok["id"], "quantity": 5}, {"product_id": short["id"], "quantity": 2}]},
        headers=cashier_h,
    )
    assert r.status_code == 409
    assert r.json()["code"] == "insufficient_stock"
    # nothing was partially applied, and no order was created
    assert stock_of(client, cashier_h, ok["id"]) == 10
    assert stock_of(client, cashier_h, short["id"]) == 1
    assert client.get("/orders", headers=cashier_h).json()["total"] == 0


def test_unknown_or_inactive_product_404(client, cashier_h, manager_h, make_product):
    p = make_product(sku="GONE", stock=5)
    client.delete(f"/products/{p['id']}", headers=manager_h)
    for pid in (p["id"], 9999):
        r = client.post("/orders", json={"items": [{"product_id": pid, "quantity": 1}]}, headers=cashier_h)
        assert r.status_code == 404


def test_order_validation(client, cashier_h):
    assert client.post("/orders", json={"items": []}, headers=cashier_h).status_code == 422
    assert client.post("/orders", json={"items": [{"product_id": 1, "quantity": 0}]}, headers=cashier_h).status_code == 422


def test_cashier_sees_only_own_orders(client, cashier_h, manager_h, make_product):
    p = make_product(sku="V", stock=10)
    mine = client.post("/orders", json={"items": [{"product_id": p["id"], "quantity": 1}]}, headers=cashier_h).json()
    theirs = client.post("/orders", json={"items": [{"product_id": p["id"], "quantity": 1}]}, headers=manager_h).json()

    assert client.get("/orders", headers=cashier_h).json()["total"] == 1
    assert client.get("/orders", headers=manager_h).json()["total"] == 2
    assert client.get(f"/orders/{mine['id']}", headers=cashier_h).status_code == 200
    assert client.get(f"/orders/{theirs['id']}", headers=cashier_h).status_code == 404


def test_cancel_restores_stock_once(client, cashier_h, manager_h, make_product, session_factory):
    p = make_product(sku="C", price="5.00", stock=10)
    order = client.post("/orders", json={"items": [{"product_id": p["id"], "quantity": 4}]}, headers=cashier_h).json()
    assert stock_of(client, cashier_h, p["id"]) == 6

    assert client.post(f"/orders/{order['id']}/cancel", headers=cashier_h).status_code == 403
    r = client.post(f"/orders/{order['id']}/cancel", headers=manager_h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert stock_of(client, cashier_h, p["id"]) == 10
    assert client.post(f"/orders/{order['id']}/cancel", headers=manager_h).status_code == 409
    assert stock_of(client, cashier_h, p["id"]) == 10  # not restored twice

    with session_factory() as db:
        reasons = [m.reason for m in db.scalars(select(StockMovement).order_by(StockMovement.id))]
    assert reasons == [MovementReason.initial, MovementReason.sale, MovementReason.cancellation]


def test_sales_summary_excludes_cancelled(client, cashier_h, manager_h, make_product):
    a = make_product(sku="S-A", price="10.00", stock=50)
    b = make_product(sku="S-B", price="3.00", stock=50)
    client.post("/orders", json={"items": [{"product_id": a["id"], "quantity": 2}]}, headers=cashier_h)
    client.post("/orders", json={"items": [{"product_id": b["id"], "quantity": 5}, {"product_id": a["id"], "quantity": 1}]}, headers=cashier_h)
    cancelled = client.post("/orders", json={"items": [{"product_id": a["id"], "quantity": 10}]}, headers=cashier_h).json()
    client.post(f"/orders/{cancelled['id']}/cancel", headers=manager_h)

    assert client.get("/reports/sales-summary", headers=cashier_h).status_code == 403
    s = client.get("/reports/sales-summary", headers=manager_h).json()
    assert s["orders_count"] == 2
    assert s["total_revenue"] == "45.00"
    top = s["top_products"]
    assert top[0]["name"] == "Product S-A" and top[0]["units_sold"] == 3 and top[0]["revenue"] == "30.00"


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": "up"}


@pytest.mark.skipif(not IS_POSTGRES, reason="needs real row locks (PostgreSQL)")
def test_concurrent_orders_never_oversell(client, session_factory, manager_h, cashier_h, make_product):
    """10 cashiers race for 3 units: exactly 3 succeed, stock ends at 0, never negative."""
    p = make_product(sku="RACE", stock=3)
    results: list[int] = []
    barrier = threading.Barrier(10)

    def worker():
        c = TestClient(app)
        barrier.wait()
        r = c.post("/orders", json={"items": [{"product_id": p["id"], "quantity": 1}]}, headers=cashier_h)
        results.append(r.status_code)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert sorted(results) == [201] * 3 + [409] * 7
    assert stock_of(client, cashier_h, p["id"]) == 0
