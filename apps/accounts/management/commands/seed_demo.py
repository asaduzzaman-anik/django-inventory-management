"""
Sample catalog, stock and order history for local use and the public demo site.

Safe to re-run: records are matched by their DEMO- codes, opening stock uses fixed
idempotency keys, and the order history is written once.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import Category, Product
from apps.inventory.models import StockAdjustment
from apps.inventory.services import adjust_stock, receive_stock, transfer_stock
from apps.purchasing.services import (
    approve_purchase_order,
    create_purchase_order,
    receive_purchase_order,
    submit_purchase_order,
)
from apps.sales.models import SalesOrder
from apps.sales.services import (
    cancel_sales_order,
    complete_sales_order,
    confirm_sales_order,
    create_sales_order,
    update_payment_status,
)
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

User = get_user_model()
D = Decimal
PCS = Product.Unit.PCS
BOX = Product.Unit.BOX
PACK = Product.Unit.PACK
KG = Product.Unit.KG

# The first demo sales order; when it exists, the order history has been written.
HISTORY_MARKER = "demo-history-so-1"

CATEGORIES = {
    "demo-hardware": "Hardware",
    "demo-electrical": "Electrical",
    "demo-packaging": "Packaging",
    "demo-office": "Office Supplies",
}

SUPPLIERS = {
    "DEMO-SUP": ("Bengal Hardware Supply", "Dhaka"),
    "DEMO-SUP-ELEC": ("Meghna Electricals", "Narayanganj"),
    "DEMO-SUP-PACK": ("PackRight Ltd", "Gazipur"),
}

WAREHOUSES = {
    "DEMO-MAIN": ("Dhaka Central Warehouse", "Dhaka"),
    "DEMO-STORE": ("Gulshan Retail Store", "Dhaka"),
    "DEMO-CTG": ("Chattogram Depot", "Chattogram"),
}

# sku: (name, category slug, supplier code, cost, price, reorder level, unit)
PRODUCTS = {
    "DEMO-BOLT": ("Hex Bolt M8 x 40mm", "demo-hardware", "DEMO-SUP", "5.00", "8.50", "10", PCS),
    "DEMO-NUT": ("Hex Nut M8", "demo-hardware", "DEMO-SUP", "1.20", "2.00", "100", PCS),
    "DEMO-SCREW": ("Wood Screw 4 x 30mm (100)", "demo-hardware", "DEMO-SUP", "95.00", "140.00", "20", BOX),
    "DEMO-HAMMER": ("Claw Hammer 16oz", "demo-hardware", "DEMO-SUP", "320.00", "450.00", "8", PCS),
    "DEMO-NAIL": ("Steel Nails 2 inch", "demo-hardware", "DEMO-SUP", "110.00", "150.00", "25", KG),
    "DEMO-CABLE": ("Copper Cable 1.5mm (90m)", "demo-electrical", "DEMO-SUP-ELEC", "2400.00", "3100.00", "10", PCS),
    "DEMO-BULB": ("LED Bulb 12W", "demo-electrical", "DEMO-SUP-ELEC", "140.00", "210.00", "50", PCS),
    "DEMO-SWITCH": ("Wall Switch 1-Gang", "demo-electrical", "DEMO-SUP-ELEC", "45.00", "75.00", "40", PCS),
    "DEMO-BOX": ("Carton Box Medium", "demo-packaging", "DEMO-SUP-PACK", "12.00", "18.00", "5", BOX),
    "DEMO-TAPE": ("Packing Tape 2 inch", "demo-packaging", "DEMO-SUP-PACK", "55.00", "85.00", "30", PCS),
    "DEMO-WRAP": ("Bubble Wrap Roll", "demo-packaging", "DEMO-SUP-PACK", "380.00", "520.00", "6", PCS),
    "DEMO-PAPER": ("A4 Paper 80gsm (500)", "demo-office", "DEMO-SUP-PACK", "420.00", "560.00", "15", PACK),
}

# warehouse code: [(sku, quantity)]. Some lines sit under the reorder level on purpose,
# so the low-stock alerts and reports have something to show.
OPENING_STOCK = {
    "DEMO-MAIN": [
        ("DEMO-BOLT", "50"),
        ("DEMO-NUT", "600"),
        ("DEMO-SCREW", "80"),
        ("DEMO-HAMMER", "30"),
        ("DEMO-NAIL", "120"),
        ("DEMO-CABLE", "25"),
        ("DEMO-BULB", "300"),
        ("DEMO-SWITCH", "200"),
        ("DEMO-TAPE", "150"),
        ("DEMO-WRAP", "20"),
        ("DEMO-PAPER", "60"),
    ],
    "DEMO-STORE": [
        ("DEMO-BOX", "20"),
        ("DEMO-HAMMER", "4"),
        ("DEMO-BULB", "40"),
        ("DEMO-SWITCH", "25"),
        ("DEMO-PAPER", "10"),
    ],
    "DEMO-CTG": [
        ("DEMO-NUT", "250"),
        ("DEMO-NAIL", "15"),
        ("DEMO-BOX", "60"),
        ("DEMO-TAPE", "12"),
    ],
}


class Command(BaseCommand):
    help = "Seed a sample catalog, opening stock and order history. Idempotent."

    def handle(self, *args, **options):
        call_command("seed_roles", verbosity=0)
        categories = {
            slug: Category.objects.get_or_create(slug=slug, defaults={"name": name, "is_active": True})[0]
            for slug, name in CATEGORIES.items()
        }
        suppliers = {
            code: Supplier.objects.get_or_create(
                code=code,
                defaults={"name": name, "city": city, "country": "Bangladesh", "is_active": True},
            )[0]
            for code, (name, city) in SUPPLIERS.items()
        }
        self.warehouses = {
            code: Warehouse.objects.get_or_create(
                code=code,
                defaults={"name": name, "city": city, "country": "Bangladesh", "is_active": True},
            )[0]
            for code, (name, city) in WAREHOUSES.items()
        }
        self.products = {}
        for sku, (name, category, supplier, cost, price, reorder, unit) in PRODUCTS.items():
            self.products[sku] = Product.objects.get_or_create(
                sku=sku,
                defaults={
                    "name": name,
                    "category": categories[category],
                    "preferred_supplier": suppliers[supplier],
                    "cost_price": D(cost),
                    "selling_price": D(price),
                    "reorder_level": D(reorder),
                    "unit": unit,
                    "is_active": True,
                },
            )[0]
        self.suppliers = suppliers

        user = User.objects.filter(is_superuser=True, is_active=True).order_by("pk").first()
        if user is None:
            self.stdout.write(self.style.WARNING("No superuser found. Create one, then re-run seed_demo for stock and orders."))
            self.stdout.write(self.style.SUCCESS("Demo catalog ready."))
            return
        self.user = user

        for code, lines in OPENING_STOCK.items():
            receive_stock(
                warehouse=self.warehouses[code],
                items=[
                    {"product": self.products[sku], "quantity": D(qty), "unit_cost": self.products[sku].cost_price}
                    for sku, qty in lines
                ],
                user=user,
                note="Opening stock",
                idempotency_key=f"demo-opening-{code.lower()}",
            )

        if SalesOrder.objects.filter(idempotency_key=HISTORY_MARKER).exists():
            self.stdout.write(self.style.SUCCESS("Demo data ready (order history already present)."))
            return
        with transaction.atomic():
            self._order_history()
        self.stdout.write(self.style.SUCCESS("Demo catalog, stock and order history ready."))

    def _items(self, lines, quantity_key, price_key, price_field):
        return [
            {
                "product": self.products[sku],
                quantity_key: D(qty),
                price_key: getattr(self.products[sku], price_field),
            }
            for sku, qty in lines
        ]

    def _purchase(self, supplier, warehouse, lines, notes):
        return create_purchase_order(
            supplier=self.suppliers[supplier],
            warehouse=self.warehouses[warehouse],
            items=self._items(lines, "quantity_ordered", "unit_cost", "cost_price"),
            user=self.user,
            notes=notes,
        )

    def _sale(self, key, warehouse, customer, lines, **extra):
        order, _created = create_sales_order(
            warehouse=self.warehouses[warehouse],
            customer_name=customer,
            items=self._items(lines, "quantity", "unit_price", "selling_price"),
            user=self.user,
            idempotency_key=key,
            **extra,
        )
        return order

    def _order_history(self):
        user = self.user

        # Purchasing: one order at each stage of the approval flow.
        received = self._purchase("DEMO-SUP", "DEMO-MAIN", [("DEMO-BOLT", "200"), ("DEMO-HAMMER", "20")], "Monthly hardware restock")
        received = submit_purchase_order(order=received, user=user)
        received = approve_purchase_order(order=received, user=user)
        receive_purchase_order(
            order=received,
            items=[{"item_id": line.pk, "quantity": line.quantity_ordered} for line in received.items.all()],
            user=user,
            note="Delivered in full",
        )

        partial = self._purchase("DEMO-SUP-ELEC", "DEMO-MAIN", [("DEMO-CABLE", "30"), ("DEMO-BULB", "200")], "Electrical stock for Q1")
        partial = submit_purchase_order(order=partial, user=user)
        partial = approve_purchase_order(order=partial, user=user)
        cable_line = partial.items.get(product=self.products["DEMO-CABLE"])
        receive_purchase_order(
            order=partial,
            items=[{"item_id": cable_line.pk, "quantity": D("30")}],
            user=user,
            note="Bulbs back-ordered by the supplier",
        )

        submitted = self._purchase("DEMO-SUP-PACK", "DEMO-STORE", [("DEMO-BOX", "100"), ("DEMO-TAPE", "60")], "Packaging for the store")
        submit_purchase_order(order=submitted, user=user)

        self._purchase("DEMO-SUP-PACK", "DEMO-CTG", [("DEMO-WRAP", "15"), ("DEMO-PAPER", "40")], "Draft: depot supplies")

        # Stock movements between and within warehouses.
        transfer_stock(
            source=self.warehouses["DEMO-MAIN"],
            destination=self.warehouses["DEMO-STORE"],
            items=[{"product": self.products["DEMO-BOLT"], "quantity": D("30")}, {"product": self.products["DEMO-SCREW"], "quantity": D("10")}],
            user=user,
            note="Weekly store replenishment",
            idempotency_key="demo-history-transfer-1",
        )
        transfer_stock(
            source=self.warehouses["DEMO-MAIN"],
            destination=self.warehouses["DEMO-CTG"],
            items=[{"product": self.products["DEMO-CABLE"], "quantity": D("8")}],
            user=user,
            note="Depot request",
            idempotency_key="demo-history-transfer-2",
        )
        adjust_stock(
            warehouse=self.warehouses["DEMO-MAIN"],
            product=self.products["DEMO-BULB"],
            quantity_change=D("-6"),
            reason=StockAdjustment.Reason.DAMAGED,
            user=user,
            note="Broken in handling",
            idempotency_key="demo-history-adjust-1",
        )
        adjust_stock(
            warehouse=self.warehouses["DEMO-CTG"],
            product=self.products["DEMO-NUT"],
            quantity_change=D("12"),
            reason=StockAdjustment.Reason.FOUND,
            user=user,
            note="Found during cycle count",
            idempotency_key="demo-history-adjust-2",
        )

        # Sales: completed, open, draft and cancelled orders.
        first = self._sale(
            HISTORY_MARKER,
            "DEMO-STORE",
            "Rahman Builders",
            [("DEMO-BOLT", "20"), ("DEMO-SWITCH", "10")],
            customer_email="orders@rahman-builders.example",
            tax_rate=D("5.00"),
        )
        confirm_sales_order(order=first, user=user)
        complete_sales_order(order=first, user=user)
        update_payment_status(order=first, user=user, payment_status=SalesOrder.PaymentStatus.PAID)

        second = self._sale("demo-history-so-2", "DEMO-MAIN", "Green Valley Interiors", [("DEMO-CABLE", "5"), ("DEMO-BULB", "60")], discount_amount=D("500.00"))
        confirm_sales_order(order=second, user=user)
        complete_sales_order(order=second, user=user)
        update_payment_status(order=second, user=user, payment_status=SalesOrder.PaymentStatus.PARTIAL)

        third = self._sale("demo-history-so-3", "DEMO-CTG", "Port City Logistics", [("DEMO-BOX", "40"), ("DEMO-NUT", "150")])
        confirm_sales_order(order=third, user=user)

        self._sale("demo-history-so-4", "DEMO-MAIN", "Sunrise Office Ltd", [("DEMO-PAPER", "25"), ("DEMO-TAPE", "10")])

        cancelled = self._sale("demo-history-so-5", "DEMO-STORE", "Walk-in customer", [("DEMO-HAMMER", "2")])
        cancel_sales_order(order=cancelled, user=user)
