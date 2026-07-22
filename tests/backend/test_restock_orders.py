"""
Tests for the restock-order POST endpoint (POST /api/restock-orders).

The endpoint mutates the in-memory `orders` list AND persists to orders.json,
so an autouse fixture snapshots and restores both around every test to keep the
suite side-effect free and the tracked data file clean.
"""
import json
import os

import pytest

import main


@pytest.fixture(autouse=True)
def restore_orders_state():
    """Snapshot the in-memory orders list and orders.json, restore them afterwards."""
    orders_path = os.path.join(main.DATA_DIR, "orders.json")

    # Snapshot in-memory list contents and the on-disk file.
    original_orders = list(main.orders)
    with open(orders_path, "r") as f:
        original_file = f.read()

    yield

    # Restore the list in place so main's reference stays valid, and rewrite the file.
    main.orders[:] = original_orders
    with open(orders_path, "w") as f:
        f.write(original_file)


def _sample_payload():
    """Two-item restock payload; max lead time is 7 (WDG) vs 5 (GSK)."""
    return {
        "budget": 5000,
        "items": [
            {
                "item_sku": "WDG-001",
                "item_name": "Industrial Widget Type A",
                "quantity": 150,
                "unit_cost": 12.5,
                "lead_time_days": 7,
            },
            {
                "item_sku": "GSK-203",
                "item_name": "High-Temperature Gasket",
                "quantity": 100,
                "unit_cost": 3.75,
                "lead_time_days": 5,
            },
        ],
    }


class TestRestockOrders:
    """Test suite for the restock-order creation endpoint."""

    def test_create_restock_order_returns_201(self, client):
        """A valid restock order is created and returns 201 with the built order."""
        response = client.post("/api/restock-orders", json=_sample_payload())
        assert response.status_code == 201

        data = response.json()
        assert data["status"] == "Submitted"
        assert data["order_number"].startswith("ORD-2025-")
        assert data["customer"] == "Internal Restock"
        # expected_delivery is gated by the slowest item (7 days), not the sum.
        assert data["lead_time_days"] == 7
        assert data["total_value"] == 150 * 12.5 + 100 * 3.75
        assert len(data["items"]) == 2

    def test_restock_items_mapped_to_order_line_shape(self, client):
        """Restock items are mapped to the orders.json line-item shape."""
        response = client.post("/api/restock-orders", json=_sample_payload())
        data = response.json()

        first = data["items"][0]
        assert set(first.keys()) == {"sku", "name", "quantity", "unit_price"}
        assert first["sku"] == "WDG-001"          # item_sku -> sku
        assert first["unit_price"] == 12.5         # unit_cost -> unit_price

    def test_restock_order_appears_in_orders(self, client):
        """A submitted order is appended and visible via GET /api/orders."""
        before = len(client.get("/api/orders").json())

        client.post("/api/restock-orders", json=_sample_payload())

        after = client.get("/api/orders").json()
        assert len(after) == before + 1
        assert any(o["status"] == "Submitted" for o in after)

    def test_submitted_status_filter_is_case_insensitive(self, client):
        """The Orders status filter matches the new Submitted status case-insensitively."""
        client.post("/api/restock-orders", json=_sample_payload())

        response = client.get("/api/orders?status=submitted")
        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert all(o["status"] == "Submitted" for o in data)

    def test_order_number_does_not_collide(self, client):
        """Sequential submissions get distinct, incrementing order numbers."""
        first = client.post("/api/restock-orders", json=_sample_payload()).json()
        second = client.post("/api/restock-orders", json=_sample_payload()).json()
        assert first["order_number"] != second["order_number"]

    def test_empty_items_rejected(self, client):
        """An order with no items is rejected with 400."""
        response = client.post("/api/restock-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400
        assert "detail" in response.json()

    def test_missing_items_field_is_validation_error(self, client):
        """A malformed payload (missing items) returns a 422 validation error."""
        response = client.post("/api/restock-orders", json={"budget": 1000})
        assert response.status_code == 422
