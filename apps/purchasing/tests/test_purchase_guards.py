from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import User, UserWarehouse
from apps.catalog.models import Category, Product
from apps.inventory.models import StockLevel
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

PASSWORD = "Str0ng-pass-word"


@pytest.fixture
def setup(db):
    call_command("seed_roles")
    category = Category.objects.create(name="Hardware", slug="hardware")
    bolt = Product.objects.create(
        sku="BOLT", name="Bolt", category=category, cost_price=Decimal("1.25"), selling_price=Decimal("2.50")
    )
    supplier = Supplier.objects.create(name="Acme", code="ACME")
    main = Warehouse.objects.create(name="Main", code="MAIN")
    manager = User.objects.create_user(username="manager", email="manager@example.com", password=PASSWORD)
    manager.groups.add(Group.objects.get(name="Warehouse Manager"))
    UserWarehouse.objects.create(user=manager, warehouse=main)
    api = APIClient()
    api.force_authenticate(user=manager)
    return {"api": api, "bolt": bolt, "supplier": supplier, "main": main}


def approved_order(setup, quantity="10.000"):
    api = setup["api"]
    created = api.post(
        "/api/v1/purchase-orders/",
        {
            "supplier": setup["supplier"].pk,
            "warehouse": setup["main"].pk,
            "items": [{"product": setup["bolt"].pk, "quantity_ordered": quantity, "unit_cost": "1.25"}],
        },
        format="json",
    )
    assert created.status_code == 201, created.data
    order_id = created.data["id"]
    assert api.post(f"/api/v1/purchase-orders/{order_id}/submit/").status_code == 200
    assert api.post(f"/api/v1/purchase-orders/{order_id}/approve/").status_code == 200
    return order_id, created.data["items"][0]["id"]


def receive(setup, order_id, item_id, quantity, key=None):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return setup["api"].post(
        f"/api/v1/purchase-orders/{order_id}/receive/",
        {"items": [{"item_id": item_id, "quantity": quantity}]},
        format="json",
        **headers,
    )


def test_an_idempotency_key_cannot_be_replayed_against_another_order(setup):
    first_order, first_item = approved_order(setup)
    second_order, second_item = approved_order(setup)
    assert receive(setup, first_order, first_item, "4.000", key="same-key").status_code == 201

    reused = receive(setup, second_order, second_item, "4.000", key="same-key")

    assert reused.status_code == 409
    assert "different purchase order" in reused.data["detail"]
    assert StockLevel.objects.get().on_hand == Decimal("4.000")


def test_fractional_quantities_are_rejected_for_pieces(setup):
    created = setup["api"].post(
        "/api/v1/purchase-orders/",
        {
            "supplier": setup["supplier"].pk,
            "warehouse": setup["main"].pk,
            "items": [{"product": setup["bolt"].pk, "quantity_ordered": "2.500", "unit_cost": "1.25"}],
        },
        format="json",
    )
    assert created.status_code == 400

    order_id, item_id = approved_order(setup)
    assert receive(setup, order_id, item_id, "1.500").status_code == 400
    assert not StockLevel.objects.exists()
