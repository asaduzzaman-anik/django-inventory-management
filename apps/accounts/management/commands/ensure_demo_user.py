"""
Create or refresh the shared, read-only demo login for the public site.

Reads DEMO_USERNAME and DEMO_PASSWORD. Safe to run on every start.
"""

import os

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User, UserWarehouse
from apps.warehouses.models import Warehouse

DEMO_ROLE = "Viewer"


class Command(BaseCommand):
    help = "Create or refresh the read-only demo user from DEMO_USERNAME and DEMO_PASSWORD."

    def add_arguments(self, parser):
        parser.add_argument("--password", default=None, help="Defaults to the DEMO_PASSWORD environment variable.")

    def handle(self, *args, **options):
        username = settings.DEMO_USERNAME
        password = options["password"] or os.environ.get("DEMO_PASSWORD", "")
        if not username or not password:
            raise CommandError("Set DEMO_USERNAME and DEMO_PASSWORD first.")

        call_command("seed_roles", verbosity=0)
        user, created = User.objects.get_or_create(
            username=username,
            defaults={"email": f"{username}@demo.invalid", "first_name": "Demo", "last_name": "Visitor"},
        )
        if user.is_superuser or user.is_staff:
            raise CommandError(f"{username} is an admin account. Choose another DEMO_USERNAME.")

        # Reset on every run, so the account always matches the published credentials and role.
        user.is_active = True
        user.set_password(password)
        user.save()
        user.groups.set([Group.objects.get(name=DEMO_ROLE)])
        # Non-admin users only see assigned warehouses, so give the demo every active one.
        assigned = set(UserWarehouse.objects.filter(user=user).values_list("warehouse_id", flat=True))
        UserWarehouse.objects.bulk_create(
            [
                UserWarehouse(user=user, warehouse_id=warehouse_id)
                for warehouse_id in Warehouse.objects.filter(is_active=True).values_list("pk", flat=True)
                if warehouse_id not in assigned
            ]
        )

        verb = "Created" if created else "Refreshed"
        self.stdout.write(self.style.SUCCESS(f"{verb} demo user {username} ({DEMO_ROLE})."))
