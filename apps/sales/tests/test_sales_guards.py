from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import User, UserWarehouse
from apps.catalog.models import Category, Product
from apps.inventory.models import StockLevel
from apps.sales.models import SalesOrder
from apps.warehouses.models import Warehouse

PASSWORD = "Str0ng-pass-word"


@pytest.fixture
def setup(db):
    call_command("seed_roles")
    category = Category.objects.create(name="Hardware", slug="hardware")
    bolt = Product.objects.create(
        sku="BOLT", name="Bolt", category=category, cost_price=Decimal("1.25"), selling_price=Decimal("2.50")
    )
    main = Warehouse.objects.create(name="Main", code="MAIN")
    StockLevel.objects.create(product=bolt, warehouse=main, on_hand=Decimal("20.000"), reserved=Decimal("0.000"))
    seller = User.objects.create_user(username="seller", email="seller@example.com", password=PASSWORD)
    seller.groups.add(Group.objects.get(name="Sales Staff"))
    UserWarehouse.objects.create(user=seller, warehouse=main)
    api = APIClient()
    api.force_authenticate(user=seller)
    return {"api": api, "bolt": bolt, "main": main}


def create_order(setup, quantity="4.000", tax_rate="0.00"):
    return setup["api"].post(
        "/api/v1/sales-orders/",
        {
            "warehouse": setup["main"].pk,
            "customer_name": "Ada Lovelace",
            "tax_rate": tax_rate,
            "items": [{"product": setup["bolt"].pk, "quantity": quantity}],
        },
        format="json",
    )


def completed_order(setup):
    api = setup["api"]
    created = create_order(setup)
    assert created.status_code == 201, created.data
    order_id = created.data["id"]
    assert api.post(f"/api/v1/sales-orders/{order_id}/confirm/").status_code == 200
    assert api.post(f"/api/v1/sales-orders/{order_id}/complete/").status_code == 200
    return order_id, created.data["items"][0]["id"]


def test_tax_rate_cannot_exceed_100_percent(setup):
    response = create_order(setup, tax_rate="150.00")
    assert response.status_code == 400
    assert "tax_rate" in response.data["errors"]
    assert not SalesOrder.objects.exists()


def test_fractional_quantity_is_rejected_for_pieces(setup):
    response = create_order(setup, quantity="1.500")
    assert response.status_code == 400
    assert not SalesOrder.objects.exists()


def test_payment_status_of_a_cancelled_order_cannot_change(setup):
    api = setup["api"]
    order_id = create_order(setup).data["id"]
    assert api.post(f"/api/v1/sales-orders/{order_id}/cancel/").status_code == 200

    response = api.patch(f"/api/v1/sales-orders/{order_id}/payment/", {"payment_status": "PAID"}, format="json")

    assert response.status_code == 409
    assert SalesOrder.objects.get(pk=order_id).payment_status == SalesOrder.PaymentStatus.UNPAID


def test_a_return_idempotency_key_cannot_be_replayed_against_another_order(setup):
    api = setup["api"]
    first_order, first_item = completed_order(setup)
    second_order, second_item = completed_order(setup)

    def return_one(order_id, item_id):
        return api.post(
            f"/api/v1/sales-orders/{order_id}/returns/",
            {"items": [{"item_id": item_id, "quantity": "1.000"}]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ret-same",
        )

    assert return_one(first_order, first_item).status_code == 201
    reused = return_one(second_order, second_item)

    assert reused.status_code == 409
    assert "different sales order" in reused.data["detail"]
    assert StockLevel.objects.get().on_hand == Decimal("13.000")
