from unittest.mock import patch

import pytest
from django.test import Client

from apps.common import views
from apps.common.storage import CloudinaryMediaStorage


def _post(job, secret=None):
    headers = {"HTTP_X_CRON_SECRET": secret} if secret is not None else {}
    return Client().post(f"/api/v1/cron/{job}/", **headers)


def test_cron_is_disabled_without_a_secret(settings):
    settings.CRON_SECRET = ""
    assert _post("scan-low-stock", "anything").status_code == 404


def test_cron_rejects_a_wrong_secret(settings):
    settings.CRON_SECRET = "right"
    assert _post("scan-low-stock", "wrong").status_code == 403
    assert _post("scan-low-stock").status_code == 403


def test_cron_returns_404_for_an_unknown_job(settings):
    settings.CRON_SECRET = "right"
    assert _post("drop-tables", "right").status_code == 404


@pytest.mark.parametrize("job", ["scan-low-stock", "weekly-movement-report"])
def test_cron_runs_the_job(settings, job):
    settings.CRON_SECRET = "right"
    with patch.dict(views.CRON_JOBS, {job: lambda: None}):
        response = _post(job, "right")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "job": job}


def test_cloudinary_names_are_unique_and_fit():
    storage = CloudinaryMediaStorage()
    first = storage.get_available_name("products/chair.jpg", max_length=100)
    second = storage.get_available_name("products/chair.jpg", max_length=100)
    assert first != second
    assert first.startswith("products/chair_") and first.endswith(".jpg")
    long_name = storage.get_available_name("products/" + "x" * 200 + ".png", max_length=100)
    assert len(long_name) <= 100 and long_name.endswith(".png")


def test_cloudinary_url_is_built_locally(monkeypatch):
    monkeypatch.setenv("CLOUDINARY_URL", "cloudinary://key:secret@demo")
    import cloudinary

    cloudinary.reset_config()
    url = CloudinaryMediaStorage().url("products/chair_ab12cd34.jpg")
    assert url.startswith("https://res.cloudinary.com/demo/image/upload/")
    assert url.endswith("/products/chair_ab12cd34.jpg")
