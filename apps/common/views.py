import logging
import secrets

from django.conf import settings
from django.http import Http404
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

logger = logging.getLogger(__name__)


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    return Response({"status": "ok"})


def _scan_low_stock():
    from apps.notifications.tasks import scan_low_stock

    scan_low_stock()


def _weekly_movement_report():
    from apps.reports.tasks import generate_scheduled_movement_report

    generate_scheduled_movement_report()


# The jobs Celery beat runs (CELERY_BEAT_SCHEDULE), callable by an external scheduler.
CRON_JOBS = {
    "scan-low-stock": _scan_low_stock,
    "weekly-movement-report": _weekly_movement_report,
}


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def run_cron_job(request, job):
    """Run a scheduled job now. Needs the X-Cron-Secret header to match CRON_SECRET."""
    expected = settings.CRON_SECRET
    if not expected or job not in CRON_JOBS:
        raise Http404
    provided = request.headers.get("X-Cron-Secret", "")
    if not secrets.compare_digest(provided.encode(), expected.encode()):
        return Response({"detail": "Invalid cron secret."}, status=403)
    logger.info("Running cron job %s", job)
    CRON_JOBS[job]()
    return Response({"status": "ok", "job": job})
