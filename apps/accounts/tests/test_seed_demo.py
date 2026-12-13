import pytest
from django.core.management import call_command

from apps.catalog.models import Product
from apps.inventory.models import InventoryTransaction, StockLevel
from apps.purchasing.models import PurchaseOrder
from apps.sales.models import SalesOrder
from apps.warehouses.models import Warehouse


def _counts():
    return (
        Product.objects.count(),
        Warehouse.objects.count(),
        StockLevel.objects.count(),
        InventoryTransaction.objects.count(),
        PurchaseOrder.objects.count(),
        SalesOrder.objects.count(),
    )


@pytest.mark.django_db
def test_seed_demo_writes_history_once(django_user_model):
    django_user_model.objects.create_superuser(
        username="demoadmin",
        email="demoadmin@example.com",
        password="Str0ng-pass-word",
    )
    call_command("seed_demo")
    first = _counts()
    call_command("seed_demo")

    assert _counts() == first
    assert Product.objects.filter(sku__startswith="DEMO-").count() == 12
    assert set(PurchaseOrder.objects.values_list("status", flat=True)) == {
        PurchaseOrder.Status.RECEIVED,
        PurchaseOrder.Status.PARTIALLY_RECEIVED,
        PurchaseOrder.Status.SUBMITTED,
        PurchaseOrder.Status.DRAFT,
    }
    assert set(SalesOrder.objects.values_list("status", flat=True)) == {
        SalesOrder.Status.COMPLETED,
        SalesOrder.Status.CONFIRMED,
        SalesOrder.Status.DRAFT,
        SalesOrder.Status.CANCELLED,
    }
    assert not StockLevel.objects.filter(on_hand__lt=0).exists()


@pytest.mark.django_db
def test_seed_demo_without_a_superuser_only_builds_the_catalog():
    call_command("seed_demo")
    assert Product.objects.filter(sku__startswith="DEMO-").count() == 12
    assert InventoryTransaction.objects.count() == 0
