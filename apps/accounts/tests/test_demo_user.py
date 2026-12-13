import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.warehouses.models import Warehouse

DEMO_PASSWORD = "Demo-pass-2026"


@pytest.fixture(autouse=True)
def demo_settings(settings, monkeypatch):
    settings.DEMO_USERNAME = "demo"
    monkeypatch.setenv("DEMO_PASSWORD", DEMO_PASSWORD)
    cache.clear()
    yield
    cache.clear()


def signed_in_demo_client():
    client = APIClient()
    tokens = client.post(
        "/api/v1/auth/login/",
        {"username": "demo", "password": DEMO_PASSWORD},
        format="json",
    ).json()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    return client


@pytest.mark.django_db
def test_ensure_demo_user_creates_a_read_only_viewer():
    call_command("ensure_demo_user")
    call_command("ensure_demo_user")

    user = User.objects.get(username="demo")
    assert list(user.groups.values_list("name", flat=True)) == ["Viewer"]
    assert not user.is_staff and not user.is_superuser
    assert user.check_password(DEMO_PASSWORD)
    assert user.has_perm("catalog.view_product")
    assert not user.has_perm("catalog.add_product")


@pytest.mark.django_db
def test_ensure_demo_user_resets_role_and_password():
    call_command("ensure_demo_user")
    user = User.objects.get(username="demo")
    user.set_password("changed-elsewhere")
    user.is_active = False
    user.save()

    call_command("ensure_demo_user")
    user.refresh_from_db()
    assert user.is_active
    assert user.check_password(DEMO_PASSWORD)


@pytest.mark.django_db
def test_ensure_demo_user_refuses_an_admin_account():
    User.objects.create_superuser(username="demo", email="demo@example.com", password="x-Str0ng-pass")
    with pytest.raises(CommandError):
        call_command("ensure_demo_user")


@pytest.mark.django_db
def test_ensure_demo_user_needs_credentials(settings):
    settings.DEMO_USERNAME = ""
    with pytest.raises(CommandError):
        call_command("ensure_demo_user")


@pytest.mark.django_db
def test_demo_user_cannot_change_password_or_profile():
    call_command("ensure_demo_user")
    client = signed_in_demo_client()

    password = client.post(
        "/api/v1/auth/change-password/",
        {"current_password": DEMO_PASSWORD, "new_password": "Another-str0ng-pass"},
        format="json",
    )
    profile = client.patch("/api/v1/auth/me/", {"first_name": "Mallory"}, format="json")

    assert password.status_code == 403
    assert profile.status_code == 403
    user = User.objects.get(username="demo")
    assert user.check_password(DEMO_PASSWORD)
    assert user.first_name == "Demo"


@pytest.mark.django_db
def test_demo_user_can_browse_but_not_write():
    call_command("ensure_demo_user")
    client = signed_in_demo_client()

    assert client.get("/api/v1/auth/me/").status_code == 200
    assert client.get("/api/v1/products/").status_code == 200
    assert client.post("/api/v1/categories/", {"name": "Nope"}, format="json").status_code == 403


@pytest.mark.django_db
def test_demo_user_sees_every_active_warehouse():
    Warehouse.objects.create(code="W1", name="One")
    Warehouse.objects.create(code="W2", name="Two")
    Warehouse.objects.create(code="W3", name="Closed", is_active=False)
    call_command("ensure_demo_user")
    call_command("ensure_demo_user")

    client = signed_in_demo_client()
    response = client.get("/api/v1/warehouses/")
    assert response.status_code == 200
    body = response.json()
    rows = body["results"] if isinstance(body, dict) else body
    assert sorted(row["code"] for row in rows) == ["W1", "W2"]
