from decimal import Decimal
from importlib import import_module
from threading import Barrier, Thread

import pytest
from django.apps import apps as django_apps
from django.db import connection, transaction
from rest_framework.exceptions import ValidationError

from apps.catalog.models import Category, Product
from apps.inventory.models import DocumentSequence, StockLevel
from apps.inventory.services import allocate_number, lock_sequence, lock_stock_rows, validate_whole_quantity
from apps.warehouses.models import Warehouse


@pytest.fixture
def products(db):
    category = Category.objects.create(name="Hardware", slug="hardware")
    prices = {"cost_price": Decimal("1.00"), "selling_price": Decimal("2.00")}
    bolt = Product.objects.create(sku="BOLT", name="Bolt", category=category, **prices)
    flour = Product.objects.create(sku="FLOUR", name="Flour", category=category, unit=Product.Unit.KG, **prices)
    main = Warehouse.objects.create(name="Main", code="MAIN")
    return {"bolt": bolt, "flour": flour, "main": main}


@pytest.mark.django_db
def test_seed_migration_adds_every_prefix_and_keeps_existing_values():
    # transaction=True tests flush the table, so run the migration's function directly.
    seed_module = import_module("apps.inventory.migrations.0004_seed_document_sequences")
    DocumentSequence.objects.all().delete()
    DocumentSequence.objects.create(prefix="SO", last_value=41)

    seed_module.seed(django_apps, None)

    seeded = dict(DocumentSequence.objects.values_list("prefix", "last_value"))
    assert set(seeded) == {"RCP", "TRF", "ADJ", "PO", "PRC", "SO", "SR", "SUP"}
    assert seeded["SO"] == 41


@pytest.mark.django_db
def test_lock_sequence_creates_a_missing_prefix_and_numbers_continue():
    with transaction.atomic():
        assert lock_sequence("NEW").last_value == 0
        assert allocate_number("NEW") == "NEW-000001"
        assert allocate_number("NEW") == "NEW-000002"


@pytest.mark.django_db(transaction=True)
def test_concurrent_number_allocation_never_deadlocks():
    DocumentSequence.objects.get_or_create(prefix="CON", defaults={"last_value": 0})
    workers = 6
    barrier = Barrier(workers)
    numbers, errors = [], []

    def worker():
        try:
            barrier.wait(timeout=10)
            with transaction.atomic():
                numbers.append(allocate_number("CON"))
        except Exception as exc:  # a deadlock surfaces here as OperationalError
            errors.append(exc)
        finally:
            connection.close()

    threads = [Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()

    assert errors == []
    assert sorted(numbers) == [f"CON-{value:06d}" for value in range(1, workers + 1)]


@pytest.mark.django_db
def test_lock_stock_rows_creates_missing_rows_and_skips_them_when_asked(products):
    bolt, flour, main = products["bolt"], products["flour"], products["main"]
    with transaction.atomic():
        assert lock_stock_rows([(bolt, main)], create=False) == {}
        locked = lock_stock_rows([(bolt, main), (flour, main)])
    assert set(locked) == {(bolt.pk, main.pk), (flour.pk, main.pk)}
    assert StockLevel.objects.count() == 2


@pytest.mark.django_db
def test_count_units_need_whole_quantities(products):
    validate_whole_quantity(products["bolt"], Decimal("3.000"))
    validate_whole_quantity(products["flour"], Decimal("2.500"))
    with pytest.raises(ValidationError):
        validate_whole_quantity(products["bolt"], Decimal("2.500"))
