import ipaddress

from django.conf import settings


def client_ip(request):
    """The client's IP address, or None.

    Behind N trusted proxies (REST_FRAMEWORK["NUM_PROXIES"]), the client is the Nth
    address from the right of X-Forwarded-For, the same rule DRF's throttles use.
    Without that setting, REMOTE_ADDR is used: X-Forwarded-For can be forged.
    """
    num_proxies = settings.REST_FRAMEWORK.get("NUM_PROXIES")
    candidate = request.META.get("REMOTE_ADDR")
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if num_proxies and forwarded:
        addresses = [part.strip() for part in forwarded.split(",") if part.strip()]
        if addresses:
            candidate = addresses[-min(num_proxies, len(addresses))]
    try:
        return str(ipaddress.ip_address(candidate)) if candidate else None
    except ValueError:
        return None
