from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('centre', '0002_initial')]

    operations = [
        migrations.AddField(
            model_name='session',
            name='prescribed_quantity',
            field=models.PositiveIntegerField(default=0, verbose_name='Nombre prescrit (autre prestation)'),
        ),
        migrations.AddField(
            model_name='session',
            name='unit_price_usd',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True, verbose_name='Tarif unitaire USD figé'),
        ),
    ]
