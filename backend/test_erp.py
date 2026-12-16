
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.erp.routes import build_router


def fake_db():
    yield None


app = FastAPI()
app.include_router(build_router(fake_db))
client = TestClient(app)


def test_erp_routes_registered():
    routes = {
        (route.path, method)
        for route in app.routes
        if hasattr(route, "methods")
        for method in route.methods
    }

    expected = {
        ("/api/products", "GET"),
        ("/api/products/{product_id}", "GET"),
        ("/api/orders", "POST"),
        ("/api/orders/{order_id}/pay", "POST"),
        ("/api/orders", "GET"),
        ("/api/orders/{order_id}", "GET"),
    }

    assert expected.issubset(routes)


def test_order_requires_customer_id():
    response = client.post(
        "/api/orders",
        json={"items": []},
    )
    assert response.status_code == 422


def test_order_requires_items():
    response = client.post(
        "/api/orders",
        json={
            "customer_id": "550e8400-e29b-41d4-a716-446655440000",
            "items": [],
        },
    )
    assert response.status_code == 422


def test_order_quantity_must_be_positive():
    response = client.post(
        "/api/orders",
        json={
            "customer_id": "550e8400-e29b-41d4-a716-446655440000",
            "items": [
                {
                    "product_id": "550e8400-e29b-41d4-a716-446655440001",
                    "quantity": 0,
                }
            ],
        },
    )
    assert response.status_code == 422


def test_order_rejects_invalid_uuid():
    response = client.post(
        "/api/orders",
        json={
            "customer_id": "invalid",
            "items": [],
        },
    )
    assert response.status_code == 422
