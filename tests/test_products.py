def test_cashier_cannot_create_but_can_read(client, cashier_h, manager_h, make_product):
    body = {"sku": "X-1", "name": "X", "price": "1.00"}
    assert client.post("/products", json=body, headers=cashier_h).status_code == 403
    p = make_product(sku="X-2")
    assert client.get(f"/products/{p['id']}", headers=cashier_h).status_code == 200


def test_create_validation(client, manager_h):
    bad = [
        {"sku": "bad sku!", "name": "X", "price": "1.00"},
        {"sku": "OK", "name": "X", "price": "-1"},
        {"sku": "OK", "name": "X", "price": "1.005"},
        {"sku": "OK", "name": "X", "price": "1", "stock_quantity": -3},
        {"sku": "OK", "name": "", "price": "1"},
    ]
    for body in bad:
        assert client.post("/products", json=body, headers=manager_h).status_code == 422, body


def test_duplicate_sku_conflict(client, make_product, manager_h):
    make_product(sku="DUP")
    r = client.post("/products", json={"sku": "DUP", "name": "Again", "price": "2"}, headers=manager_h)
    assert r.status_code == 409


def test_unknown_category_is_404(client, manager_h):
    r = client.post(
        "/products",
        json={"sku": "C-1", "name": "X", "price": "1", "category_id": 999},
        headers=manager_h,
    )
    assert r.status_code == 404


def test_search_filter_and_pagination(client, manager_h, cashier_h, make_product):
    cat = client.post("/categories", json={"name": "Drinks"}, headers=manager_h).json()
    make_product(sku="COLA", name="Cola Can", stock=2, category_id=cat["id"])
    make_product(sku="JUICE", name="Orange Juice", stock=50, category_id=cat["id"])
    make_product(sku="BREAD", name="Bread", stock=30)

    r = client.get("/products", params={"q": "cola"}, headers=cashier_h).json()
    assert r["total"] == 1 and r["items"][0]["sku"] == "COLA"
    assert client.get("/products", params={"category_id": cat["id"]}, headers=cashier_h).json()["total"] == 2
    low = client.get("/products", params={"low_stock_below": 5}, headers=cashier_h).json()
    assert [p["sku"] for p in low["items"]] == ["COLA"]

    page = client.get("/products", params={"limit": 2, "offset": 1}, headers=cashier_h).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert client.get("/products", params={"limit": 1000}, headers=cashier_h).status_code == 422


def test_update_cannot_touch_stock_and_soft_delete_hides_product(client, manager_h, cashier_h, make_product):
    p = make_product(sku="U-1", stock=5)
    r = client.patch(f"/products/{p['id']}", json={"price": "99.50", "stock_quantity": 999}, headers=manager_h)
    assert r.status_code == 200
    assert r.json()["price"] == "99.50" and r.json()["stock_quantity"] == 5  # stock ignored

    assert client.delete(f"/products/{p['id']}", headers=manager_h).status_code == 204
    assert client.get("/products", headers=cashier_h).json()["total"] == 0
    assert client.get("/products", params={"include_inactive": True}, headers=cashier_h).json()["total"] == 1


def test_restock(client, manager_h, cashier_h, make_product):
    p = make_product(sku="R-1", stock=1)
    r = client.post(f"/products/{p['id']}/restock", json={"quantity": 9}, headers=manager_h)
    assert r.json()["stock_quantity"] == 10
    assert client.post(f"/products/{p['id']}/restock", json={"quantity": 0}, headers=manager_h).status_code == 422
    assert client.post(f"/products/{p['id']}/restock", json={"quantity": 5}, headers=cashier_h).status_code == 403
    assert client.post("/products/9999/restock", json={"quantity": 5}, headers=manager_h).status_code == 404
