from django.db import migrations

# Every prefix the services number documents with. Seeding the rows means
# allocation only ever locks an existing row (see inventory.services.lock_sequence).
PREFIXES = ["RCP", "TRF", "ADJ", "PO", "PRC", "SO", "SR", "SUP"]


def seed(apps, schema_editor):
    DocumentSequence = apps.get_model("inventory", "DocumentSequence")
    for prefix in PREFIXES:
        DocumentSequence.objects.get_or_create(prefix=prefix, defaults={"last_value": 0})


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0003_list_ordering_indexes"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
