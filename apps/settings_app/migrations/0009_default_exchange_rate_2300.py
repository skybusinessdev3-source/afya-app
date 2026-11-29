from decimal import Decimal
from django.db import migrations


def update_seeded_default_rate(apps, schema_editor):
    ExchangeRate = apps.get_model("settings_app", "ExchangeRate")
    ExchangeRate.objects.filter(
        currency_from="USD",
        currency_to="FC",
        rate=Decimal("2250"),
        effective_from__date="2026-01-01",
        created_by__isnull=True,
    ).update(rate=Decimal("2300"))


class Migration(migrations.Migration):
    dependencies = [("settings_app", "0008_medicine_osteopathy_split_category")]

    operations = [migrations.RunPython(update_seeded_default_rate, migrations.RunPython.noop)]
