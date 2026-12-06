def test_register_creates_cashier_and_login_works(client):
    r = client.post(
        "/auth/register",
        json={"email": "New@Example.com", "full_name": "New User", "password": "password123"},
    )
    assert r.status_code == 201
    assert r.json()["role"] == "cashier"
    assert r.json()["email"] == "new@example.com"  # normalised

    r = client.post("/auth/login", data={"username": "new@example.com", "password": "password123"})
    assert r.status_code == 200
    token = r.json()["access_token"]

    me = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert "hashed_password" not in me.json()


def test_duplicate_email_conflict(client):
    body = {"email": "a@example.com", "full_name": "A", "password": "password123"}
    assert client.post("/auth/register", json=body).status_code == 201
    r = client.post("/auth/register", json=body)
    assert r.status_code == 409
    assert r.json()["code"] == "conflict"


def test_wrong_password_and_unknown_user_look_identical(client, cashier_h):
    bad_pw = client.post("/auth/login", data={"username": "cashier@example.com", "password": "nope-nope"})
    unknown = client.post("/auth/login", data={"username": "ghost@example.com", "password": "nope-nope"})
    assert bad_pw.status_code == unknown.status_code == 401
    assert bad_pw.json() == unknown.json()


def test_protected_routes_require_valid_token(client):
    assert client.get("/products").status_code == 401
    r = client.get("/users/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_weak_password_rejected(client):
    r = client.post(
        "/auth/register", json={"email": "a@example.com", "full_name": "A", "password": "short"}
    )
    assert r.status_code == 422


def test_rbac_user_management(client, admin_h, manager_h, cashier_h):
    body = {"email": "m2@example.com", "full_name": "M2", "password": "password123", "role": "manager"}
    assert client.post("/users", json=body, headers=cashier_h).status_code == 403
    assert client.post("/users", json=body, headers=manager_h).status_code == 403
    r = client.post("/users", json=body, headers=admin_h)
    assert r.status_code == 201 and r.json()["role"] == "manager"
    assert client.get("/users", headers=admin_h).json()["total"] >= 4
    assert client.get("/users", headers=cashier_h).status_code == 403
