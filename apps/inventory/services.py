from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Case, CharField, DecimalField, ExpressionWrapper, F, Q, Value, When
from django.db.models.functions import Coalesce
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.models import AuditLog
from apps.audit.services import log_audit
from apps.inventory.models import (
    DocumentSequence,
    InventoryTransaction,
    StockAdjustment,
    StockLevel,
    StockReceipt,
    StockReceiptItem,
    StockTransfer,
    StockTransferItem,
)

RECEIPT_PREFIX = "RCP"
TRANSFER_PREFIX = "TRF"
ADJUSTMENT_PREFIX = "ADJ"
# Units counted in whole numbers. Quantities for these must have no fraction.
COUNT_UNITS = {"pcs", "box", "pack"}
OUTBOUND_REASONS = {
    StockAdjustment.Reason.DAMAGED,
    StockAdjustment.Reason.LOST,
    StockAdjustment.Reason.EXPIRED,
}


class Conflict(APIException):
    status_code = 409
    default_detail = "This idempotency key was already used."
    default_code = "conflict"


def validate_whole_quantity(product, quantity, field="items"):
    """Reject fractional quantities for products counted in whole units (pcs, box, pack)."""
    if product.unit in COUNT_UNITS and quantity != quantity.to_integral_value():
        raise ValidationError({field: f"{product.sku} is counted in whole {product.unit}; use a whole number."})


class BusinessRuleError(APIException):
    status_code = 409
    default_detail = "The request conflicts with the current stock."
    default_code = "business_rule"


def stock_queryset():
    available = ExpressionWrapper(
        F("on_hand") - F("reserved"),
        output_field=DecimalField(max_digits=12, decimal_places=3),
    )
    annotated = StockLevel.objects.select_related("product", "product__category", "warehouse").annotate(
        available=available,
        effective_reorder_level=Coalesce("reorder_level", "product__reorder_level"),
    )
    return annotated.annotate(
        status=Case(
            When(available__lte=0, then=Value("OUT")),
            When(
                Q(available__gt=0)
                & Q(effective_reorder_level__gt=0)
                & Q(available__lte=F("effective_reorder_level")),
                then=Value("LOW"),
            ),
            default=Value("IN_STOCK"),
            output_field=CharField(),
        )
    )


def receive_stock(*, warehouse, items, user, note="", idempotency_key=None, request=None):
    replay = _existing_receipt(idempotency_key, user)
    if replay is not None:
        return replay, False

    _validate_receipt(warehouse, items)
    try:
        with transaction.atomic():
            receipt = _post_receipt(
                warehouse=warehouse,
                items=items,
                user=user,
                note=note,
                idempotency_key=idempotency_key,
                request=request,
            )
    except IntegrityError:
        replay = _existing_receipt(idempotency_key, user)
        if replay is not None:
            return replay, False
        raise
    return receipt, True


def _validate_receipt(warehouse, items):
    if not warehouse.is_active:
        raise ValidationError({"warehouse": "Choose an active warehouse."})
    if not items:
        raise ValidationError({"items": "Add at least one line."})

    product_ids = [item["product"].pk for item in items]
    if len(product_ids) != len(set(product_ids)):
        raise ValidationError({"items": "Each product can appear only once."})

    for item in items:
        product = item["product"]
        if not product.is_active:
            raise ValidationError({"items": f"{product.sku} is inactive."})
        if item["quantity"] <= 0:
            raise ValidationError({"items": "Quantity must be greater than zero."})
        validate_whole_quantity(product, item["quantity"])
        if item["unit_cost"] < 0:
            raise ValidationError({"items": "Unit cost cannot be negative."})


def _post_receipt(*, warehouse, items, user, note, idempotency_key, request):
    ordered_items = sorted(items, key=lambda item: item["product"].pk)
    locked = lock_stock_rows([(item["product"], warehouse) for item in ordered_items])

    # Take the number last: the sequence row stays locked until commit.
    receipt = StockReceipt.objects.create(
        number=_next_number(RECEIPT_PREFIX),
        warehouse=warehouse,
        note=note,
        idempotency_key=idempotency_key or None,
        created_by=user,
    )
    for item in ordered_items:
        stock = locked[(item["product"].pk, warehouse.pk)]
        stock.on_hand = stock.on_hand + item["quantity"]
        stock.save(update_fields=["on_hand", "updated_at"])
        movement = InventoryTransaction.objects.create(
            product=item["product"],
            warehouse=warehouse,
            transaction_type=InventoryTransaction.Type.RECEIPT,
            quantity_change=item["quantity"],
            balance_after=stock.on_hand,
            unit_cost=item["unit_cost"],
            reference_type="stock_receipt",
            reference_id=receipt.pk,
            reference_code=receipt.number,
            note=(note or "")[:255],
            created_by=user,
        )
        StockReceiptItem.objects.create(
            receipt=receipt,
            product=item["product"],
            quantity=item["quantity"],
            unit_cost=item["unit_cost"],
            transaction=movement,
        )

    log_audit(
        user=user,
        action=AuditLog.Action.RECEIVE,
        instance=receipt,
        metadata={
            "number": receipt.number,
            "warehouse_id": warehouse.pk,
            "lines": [
                {"product_id": item["product"].pk, "quantity": str(item["quantity"])}
                for item in ordered_items
            ],
        },
        request=request,
    )
    _schedule_alerts([(item["product"].pk, warehouse.pk) for item in ordered_items])
    return _receipt_with_lines(receipt.pk)


def lock_sequence(prefix):
    """Return the DocumentSequence row for prefix, locked until the transaction ends.

    Lock first and insert only when the row is missing. Inserting first and catching the
    duplicate leaves an InnoDB shared lock on the row, and two callers then deadlock
    upgrading it. Migrations seed the known prefixes, so the insert path is rare.
    """
    sequence = DocumentSequence.objects.select_for_update().filter(prefix=prefix).first()
    if sequence is not None:
        return sequence
    try:
        with transaction.atomic():
            DocumentSequence.objects.create(prefix=prefix, last_value=0)
    except IntegrityError:
        pass
    return DocumentSequence.objects.select_for_update().get(prefix=prefix)


def _next_number(prefix):
    sequence = lock_sequence(prefix)
    sequence.last_value += 1
    sequence.save(update_fields=["last_value"])
    return f"{prefix}-{sequence.last_value:06d}"


def _existing_receipt(idempotency_key, user):
    if not idempotency_key:
        return None
    existing = _receipt_queryset().filter(idempotency_key=idempotency_key).first()
    if existing is None:
        return None
    if existing.created_by_id != user.pk:
        raise Conflict()
    return existing


def _receipt_with_lines(receipt_id):
    return _receipt_queryset().get(pk=receipt_id)


def _receipt_queryset():
    return StockReceipt.objects.select_related("warehouse").prefetch_related("items__product")


def transfer_stock(*, source, destination, items, user, note="", idempotency_key=None, request=None):
    replay = _existing_document(_transfer_queryset(), idempotency_key, user)
    if replay is not None:
        return replay, False

    _validate_transfer(source, destination, items)
    try:
        with transaction.atomic():
            document = _post_transfer(
                source=source,
                destination=destination,
                items=items,
                user=user,
                note=note,
                idempotency_key=idempotency_key,
                request=request,
            )
    except IntegrityError:
        replay = _existing_document(_transfer_queryset(), idempotency_key, user)
        if replay is not None:
            return replay, False
        raise
    return document, True


def adjust_stock(*, warehouse, product, quantity_change, reason, user, note="", idempotency_key=None, request=None):
    replay = _existing_document(_adjustment_queryset(), idempotency_key, user)
    if replay is not None:
        return replay, False

    _validate_adjustment(warehouse, product, quantity_change, reason, note)
    try:
        with transaction.atomic():
            document = _post_adjustment(
                warehouse=warehouse,
                product=product,
                quantity_change=quantity_change,
                reason=reason,
                user=user,
                note=note,
                idempotency_key=idempotency_key,
                request=request,
            )
    except IntegrityError:
        replay = _existing_document(_adjustment_queryset(), idempotency_key, user)
        if replay is not None:
            return replay, False
        raise
    return document, True


def _validate_transfer(source, destination, items):
    if source.pk == destination.pk:
        raise ValidationError({"destination_warehouse": "Source and destination must be different warehouses."})
    if not source.is_active or not destination.is_active:
        raise ValidationError({"warehouse": "Choose active warehouses."})
    if not items:
        raise ValidationError({"items": "Add at least one line."})

    product_ids = [item["product"].pk for item in items]
    if len(product_ids) != len(set(product_ids)):
        raise ValidationError({"items": "Each product can appear only once."})

    for item in items:
        product = item["product"]
        if not product.is_active:
            raise ValidationError({"items": f"{product.sku} is inactive."})
        if item["quantity"] <= 0:
            raise ValidationError({"items": "Quantity must be greater than zero."})
        validate_whole_quantity(product, item["quantity"])


def _post_transfer(*, source, destination, items, user, note, idempotency_key, request):
    ordered_items = sorted(items, key=lambda item: item["product"].pk)
    pairs = []
    for item in ordered_items:
        pairs.append((item["product"], source))
        pairs.append((item["product"], destination))
    locked = lock_stock_rows(pairs)

    for item in ordered_items:
        stock = locked[(item["product"].pk, source.pk)]
        available = stock.on_hand - stock.reserved
        if available < item["quantity"]:
            raise BusinessRuleError(f"Insufficient available stock for {item['product'].sku}.")

    document = StockTransfer.objects.create(
        number=_next_number(TRANSFER_PREFIX),
        source_warehouse=source,
        destination_warehouse=destination,
        note=note,
        idempotency_key=idempotency_key or None,
        created_by=user,
    )
    for item in ordered_items:
        product = item["product"]
        quantity = item["quantity"]
        source_stock = locked[(product.pk, source.pk)]
        destination_stock = locked[(product.pk, destination.pk)]
        source_stock.on_hand = source_stock.on_hand - quantity
        source_stock.save(update_fields=["on_hand", "updated_at"])
        destination_stock.on_hand = destination_stock.on_hand + quantity
        destination_stock.save(update_fields=["on_hand", "updated_at"])
        movement_out = InventoryTransaction.objects.create(
            product=product,
            warehouse=source,
            transaction_type=InventoryTransaction.Type.TRANSFER_OUT,
            quantity_change=-quantity,
            balance_after=source_stock.on_hand,
            reference_type="stock_transfer",
            reference_id=document.pk,
            reference_code=document.number,
            note=(note or "")[:255],
            created_by=user,
        )
        movement_in = InventoryTransaction.objects.create(
            product=product,
            warehouse=destination,
            transaction_type=InventoryTransaction.Type.TRANSFER_IN,
            quantity_change=quantity,
            balance_after=destination_stock.on_hand,
            reference_type="stock_transfer",
            reference_id=document.pk,
            reference_code=document.number,
            note=(note or "")[:255],
            created_by=user,
        )
        StockTransferItem.objects.create(
            transfer=document,
            product=product,
            quantity=quantity,
            transaction_out=movement_out,
            transaction_in=movement_in,
        )

    log_audit(
        user=user,
        action=AuditLog.Action.TRANSFER,
        instance=document,
        metadata={
            "number": document.number,
            "source_warehouse_id": source.pk,
            "destination_warehouse_id": destination.pk,
            "lines": [
                {"product_id": item["product"].pk, "quantity": str(item["quantity"])} for item in ordered_items
            ],
        },
        request=request,
    )
    _schedule_alerts(
        [(item["product"].pk, source.pk) for item in ordered_items]
        + [(item["product"].pk, destination.pk) for item in ordered_items]
    )
    _schedule_document_notification("transfer", document.pk)
    return _transfer_queryset().get(pk=document.pk)


def _validate_adjustment(warehouse, product, quantity_change, reason, note):
    if not warehouse.is_active:
        raise ValidationError({"warehouse": "Choose an active warehouse."})
    if not product.is_active:
        raise ValidationError({"product": f"{product.sku} is inactive."})
    if quantity_change == 0:
        raise ValidationError({"quantity_change": "Quantity change cannot be zero."})
    validate_whole_quantity(product, quantity_change, field="quantity_change")
    if reason == StockAdjustment.Reason.FOUND and quantity_change < 0:
        raise ValidationError({"quantity_change": "Found stock must increase on-hand."})
    if reason in OUTBOUND_REASONS and quantity_change > 0:
        raise ValidationError({"quantity_change": "This reason must decrease on-hand."})
    if reason == StockAdjustment.Reason.OTHER and not (note or "").strip():
        raise ValidationError({"note": "A note is required when the reason is OTHER."})


def _post_adjustment(*, warehouse, product, quantity_change, reason, user, note, idempotency_key, request):
    locked = lock_stock_rows([(product, warehouse)])
    stock = locked[(product.pk, warehouse.pk)]
    new_on_hand = stock.on_hand + quantity_change
    if new_on_hand < stock.reserved:
        raise BusinessRuleError("Adjustment would drop on-hand below reserved stock.")

    stock.on_hand = new_on_hand
    stock.save(update_fields=["on_hand", "updated_at"])
    transaction_type = (
        InventoryTransaction.Type.ADJUSTMENT_IN if quantity_change > 0 else InventoryTransaction.Type.ADJUSTMENT_OUT
    )
    document = StockAdjustment.objects.create(
        number=_next_number(ADJUSTMENT_PREFIX),
        warehouse=warehouse,
        product=product,
        quantity_change=quantity_change,
        reason=reason,
        note=note,
        idempotency_key=idempotency_key or None,
        created_by=user,
    )
    movement = InventoryTransaction.objects.create(
        product=product,
        warehouse=warehouse,
        transaction_type=transaction_type,
        quantity_change=quantity_change,
        balance_after=stock.on_hand,
        reference_type="stock_adjustment",
        reference_id=document.pk,
        reference_code=document.number,
        note=(note or "")[:255],
        created_by=user,
    )
    document.transaction = movement
    document.save(update_fields=["transaction"])

    log_audit(
        user=user,
        action=AuditLog.Action.ADJUST,
        instance=document,
        metadata={
            "number": document.number,
            "warehouse_id": warehouse.pk,
            "product_id": product.pk,
            "quantity_change": str(quantity_change),
            "reason": reason,
        },
        request=request,
    )
    _schedule_alerts([(product.pk, warehouse.pk)])
    _schedule_document_notification("adjustment", document.pk)
    return _adjustment_queryset().get(pk=document.pk)


def lock_stock_rows(pairs, *, create=True):
    """Lock the StockLevel rows for (product, warehouse) pairs, always in primary-key order.

    Every stock write goes through here, so concurrent postings take row locks in the same
    order and cannot deadlock on each other. Missing rows are created first when create is
    True, otherwise left out of the result. Returns {(product_id, warehouse_id): stock}.
    """
    wanted = {(product.pk, warehouse.pk): (product, warehouse) for product, warehouse in pairs}
    if not wanted:
        return {}
    match = Q()
    for product_id, warehouse_id in wanted:
        match |= Q(product_id=product_id, warehouse_id=warehouse_id)
    ids = {
        (product_id, warehouse_id): pk
        for pk, product_id, warehouse_id in StockLevel.objects.filter(match).values_list(
            "pk", "product_id", "warehouse_id"
        )
    }
    if create:
        for key, (product, warehouse) in wanted.items():
            if key not in ids:
                ids[key] = _create_stock(product, warehouse)
    locked = StockLevel.objects.select_for_update().filter(pk__in=ids.values()).order_by("pk")
    return {(stock.product_id, stock.warehouse_id): stock for stock in locked}


def _create_stock(product, warehouse):
    """Create an empty StockLevel row, or find the one a concurrent request just created."""
    try:
        with transaction.atomic():
            return StockLevel.objects.create(
                product=product,
                warehouse=warehouse,
                on_hand=Decimal("0.000"),
                reserved=Decimal("0.000"),
            ).pk
    except IntegrityError:
        return StockLevel.objects.values_list("pk", flat=True).get(product=product, warehouse=warehouse)


def _existing_document(queryset, idempotency_key, user):
    if not idempotency_key:
        return None
    existing = queryset.filter(idempotency_key=idempotency_key).first()
    if existing is None:
        return None
    if existing.created_by_id != user.pk:
        raise Conflict()
    return existing


def _transfer_queryset():
    return StockTransfer.objects.select_related(
        "source_warehouse",
        "destination_warehouse",
    ).prefetch_related("items__product")


def _adjustment_queryset():
    return StockAdjustment.objects.select_related("warehouse", "product")


def allocate_number(prefix):
    return _next_number(prefix)


def post_stock_increase(
    *,
    warehouse,
    lines,
    user,
    transaction_type,
    reference_type,
    reference_id,
    reference_code,
    note="",
):
    """Increase on-hand and write ledger rows. Caller must already be inside transaction.atomic()."""
    ordered = sorted(lines, key=lambda item: item["product"].pk)
    locked = lock_stock_rows([(item["product"], warehouse) for item in ordered])
    movements = []
    for item in ordered:
        stock = locked[(item["product"].pk, warehouse.pk)]
        stock.on_hand = stock.on_hand + item["quantity"]
        stock.save(update_fields=["on_hand", "updated_at"])
        movements.append(
            InventoryTransaction.objects.create(
                product=item["product"],
                warehouse=warehouse,
                transaction_type=transaction_type,
                quantity_change=item["quantity"],
                balance_after=stock.on_hand,
                unit_cost=item.get("unit_cost"),
                reference_type=reference_type,
                reference_id=reference_id,
                reference_code=reference_code,
                note=(note or "")[:255],
                created_by=user,
            )
        )
    _schedule_alerts([(item["product"].pk, warehouse.pk) for item in ordered])
    return movements


def reserve_stock(*, warehouse, lines):
    """Increase reserved when every line fits in available stock. Caller holds transaction.atomic()."""
    ordered = sorted(lines, key=lambda item: item["product"].pk)
    locked = lock_stock_rows([(item["product"], warehouse) for item in ordered])
    for item in ordered:
        stock = locked[(item["product"].pk, warehouse.pk)]
        if stock.on_hand - stock.reserved < item["quantity"]:
            raise BusinessRuleError(f"Insufficient available stock for {item['product'].sku}.")
    for item in ordered:
        stock = locked[(item["product"].pk, warehouse.pk)]
        stock.reserved = stock.reserved + item["quantity"]
        stock.save(update_fields=["reserved", "updated_at"])
    _schedule_alerts([(item["product"].pk, warehouse.pk) for item in ordered])


def release_reservation(*, warehouse, lines):
    """Decrease reserved. Caller holds transaction.atomic()."""
    ordered = sorted(lines, key=lambda item: item["product"].pk)
    locked = _locked_stock(warehouse, [item["product"] for item in ordered])
    for item in ordered:
        stock = locked.get(item["product"].pk)
        if stock is None or stock.reserved < item["quantity"]:
            raise BusinessRuleError(f"Reserved stock for {item['product'].sku} is missing.")
        stock.reserved = stock.reserved - item["quantity"]
        stock.save(update_fields=["reserved", "updated_at"])
    _schedule_alerts([(item["product"].pk, warehouse.pk) for item in ordered])


def post_sale(*, warehouse, lines, user, reference_type, reference_id, reference_code, note=""):
    """Decrease on-hand and reserved and write SALE rows. Caller holds transaction.atomic()."""
    ordered = sorted(lines, key=lambda item: item["product"].pk)
    locked = _locked_stock(warehouse, [item["product"] for item in ordered])
    for item in ordered:
        stock = locked.get(item["product"].pk)
        if stock is None or stock.on_hand < item["quantity"] or stock.reserved < item["quantity"]:
            raise BusinessRuleError(f"Cannot complete the sale for {item['product'].sku}.")
    movements = []
    for item in ordered:
        stock = locked[item["product"].pk]
        stock.on_hand = stock.on_hand - item["quantity"]
        stock.reserved = stock.reserved - item["quantity"]
        stock.save(update_fields=["on_hand", "reserved", "updated_at"])
        movements.append(
            InventoryTransaction.objects.create(
                product=item["product"],
                warehouse=warehouse,
                transaction_type=InventoryTransaction.Type.SALE,
                quantity_change=-item["quantity"],
                balance_after=stock.on_hand,
                reference_type=reference_type,
                reference_id=reference_id,
                reference_code=reference_code,
                note=(note or "")[:255],
                created_by=user,
            )
        )
    _schedule_alerts([(item["product"].pk, warehouse.pk) for item in ordered])
    return movements


def _schedule_alerts(pairs):
    from apps.notifications.services import enqueue_stock_alerts
    from apps.reports.services import invalidate_dashboard_cache

    enqueue_stock_alerts(pairs)
    transaction.on_commit(invalidate_dashboard_cache)


def _schedule_document_notification(kind, document_id):
    def _send(kind=kind, document_id=document_id):
        from apps.notifications.services import notify_adjustment, notify_transfer

        if kind == "transfer":
            notify_transfer(document_id)
        else:
            notify_adjustment(document_id)

    transaction.on_commit(_send)


def _locked_stock(warehouse, products):
    """Lock existing rows for products in warehouse, keyed by product id. Missing rows are omitted."""
    locked = lock_stock_rows([(product, warehouse) for product in products], create=False)
    return {product_id: stock for (product_id, _), stock in locked.items()}
