import functools
import logging

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.inventory.services import stock_queryset
from apps.notifications.models import Notification, StockAlertState

logger = logging.getLogger(__name__)
User = get_user_model()


def _logged_failures(func):
    """Log instead of raising: these run after commit, when an error can only mislead the client."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception:
            logger.exception("%s failed", func.__name__)
            return None

    return wrapper


def operational_recipients(*warehouses):
    """Active Super Admins, plus Warehouse Managers assigned to any of the warehouses."""
    warehouse_ids = [warehouse.pk for warehouse in warehouses]
    return (
        User.objects.filter(is_active=True)
        .filter(
            Q(groups__name="Super Admin")
            | Q(
                groups__name="Warehouse Manager",
                warehouse_assignments__warehouse_id__in=warehouse_ids,
            )
        )
        .distinct()
    )


def create_notifications(*, recipients, category, title, body, entity_type, entity_id):
    """Create one notification per recipient and queue their emails.

    Runs after the triggering write has committed, so a failure here is logged
    rather than raised: it must not turn a saved change into an error response.
    """
    created = []
    try:
        for user in recipients:
            note = Notification.objects.create(
                recipient=user,
                category=category,
                title=title,
                body=body,
                entity_type=entity_type,
                entity_id=str(entity_id),
            )
            created.append(note)
            if user.email:
                _enqueue_email(note.pk)
    except Exception:
        logger.exception("Failed to create %s notifications for %s %s", category, entity_type, entity_id)
    return created


def enqueue_stock_alerts(pairs):
    unique = list({(product_id, warehouse_id) for product_id, warehouse_id in pairs})
    if not unique:
        return

    def _send(unique=unique):
        from apps.notifications.tasks import evaluate_stock_alert

        for product_id, warehouse_id in unique:
            try:
                evaluate_stock_alert.delay(product_id, warehouse_id)
            except Exception:
                logger.exception(
                    "Failed to enqueue stock alert for product %s warehouse %s",
                    product_id,
                    warehouse_id,
                )

    transaction.on_commit(_send)


def evaluate_stock_level(product_id, warehouse_id):
    stock = stock_queryset().filter(product_id=product_id, warehouse_id=warehouse_id).first()
    if stock is None:
        return
    current = set(
        StockAlertState.objects.filter(product_id=product_id, warehouse_id=warehouse_id).values_list(
            "alert_type", flat=True
        )
    )
    _apply_alert_state(stock, current)


def scan_all_stock():
    """Bring every stock row's alert state up to date in one pass over the stock table."""
    states = {}
    for product_id, warehouse_id, alert_type in StockAlertState.objects.values_list(
        "product_id", "warehouse_id", "alert_type"
    ):
        states.setdefault((product_id, warehouse_id), set()).add(alert_type)

    recipients_by_warehouse = {}

    def recipients_for(warehouse):
        if warehouse.pk not in recipients_by_warehouse:
            recipients_by_warehouse[warehouse.pk] = list(operational_recipients(warehouse))
        return recipients_by_warehouse[warehouse.pk]

    for stock in stock_queryset().order_by("pk").iterator(chunk_size=500):
        current = states.get((stock.product_id, stock.warehouse_id), set())
        _apply_alert_state(stock, current, recipients_for=recipients_for)


def _apply_alert_state(stock, current, recipients_for=None):
    """Open or clear LOW/OUT alerts for one stock row. ``current`` holds its open alert types."""
    if stock.status == "OUT":
        wanted, other = StockAlertState.AlertType.OUT, StockAlertState.AlertType.LOW
        category = Notification.Category.OUT_OF_STOCK
    elif stock.status == "LOW":
        wanted, other = StockAlertState.AlertType.LOW, StockAlertState.AlertType.OUT
        category = Notification.Category.LOW_STOCK
    else:
        if current:
            StockAlertState.objects.filter(product_id=stock.product_id, warehouse_id=stock.warehouse_id).delete()
        return

    if wanted not in current:
        _open_alert(stock, wanted, category, recipients_for=recipients_for)
    if other in current:
        _clear_alert(stock.product_id, stock.warehouse_id, other)


@_logged_failures
def notify_transfer(transfer_id):
    from apps.inventory.models import StockTransfer

    document = StockTransfer.objects.select_related("source_warehouse", "destination_warehouse").get(pk=transfer_id)
    notify_document(
        warehouses=[document.source_warehouse, document.destination_warehouse],
        category=Notification.Category.TRANSFER_COMPLETED,
        title=f"{document.number} completed",
        body=f"Stock moved from {document.source_warehouse.code} to {document.destination_warehouse.code}.",
        entity_type="inventory.StockTransfer",
        entity_id=document.pk,
    )


@_logged_failures
def notify_adjustment(adjustment_id):
    from apps.inventory.models import StockAdjustment

    document = StockAdjustment.objects.select_related("warehouse", "product").get(pk=adjustment_id)
    notify_document(
        warehouses=[document.warehouse],
        category=Notification.Category.ADJUSTMENT,
        title=f"{document.number} posted",
        body=f"{document.product.sku} adjusted by {document.quantity_change} at {document.warehouse.code}.",
        entity_type="inventory.StockAdjustment",
        entity_id=document.pk,
    )


def notify_document(*, warehouses, category, title, body, entity_type, entity_id):
    create_notifications(
        recipients=list(operational_recipients(*warehouses)),
        category=category,
        title=title,
        body=body,
        entity_type=entity_type,
        entity_id=entity_id,
    )


def _open_alert(stock, alert_type, category, recipients_for=None):
    try:
        with transaction.atomic():
            StockAlertState.objects.create(
                product_id=stock.product_id,
                warehouse_id=stock.warehouse_id,
                alert_type=alert_type,
                last_notified_at=timezone.now(),
            )
    except IntegrityError:
        return
    label = "out of stock" if alert_type == StockAlertState.AlertType.OUT else "low"
    recipients = recipients_for(stock.warehouse) if recipients_for else list(operational_recipients(stock.warehouse))
    create_notifications(
        recipients=recipients,
        category=category,
        title=f"{stock.product.sku} is {label} at {stock.warehouse.code}",
        body=f"Available quantity is {stock.available}.",
        entity_type="inventory.StockLevel",
        entity_id=stock.pk,
    )


def _clear_alert(product_id, warehouse_id, alert_type):
    StockAlertState.objects.filter(
        product_id=product_id,
        warehouse_id=warehouse_id,
        alert_type=alert_type,
    ).delete()


def _enqueue_email(notification_id):
    from apps.notifications.tasks import send_notification_email

    try:
        send_notification_email.delay(notification_id)
    except Exception:
        logger.exception("Failed to enqueue notification email %s", notification_id)
