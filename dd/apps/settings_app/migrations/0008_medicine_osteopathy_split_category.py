from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('settings_app', '0007_homecaresplitconfig_consultation'),
    ]

    operations = [
        migrations.AlterField(
            model_name='medicinesplitconfig',
            name='category',
            field=models.CharField(
                choices=[
                    ('GENERAL_CONSULTATION', 'Médecine générale — Consultation'),
                    ('GENERAL_OTHER', 'Médecine générale — Autre prestation'),
                    ('MANUAL', 'Médecine manuelle'),
                    ('MANUAL_OSTEOPATHY', 'Médecine manuelle — Ostéopathie'),
                    ('MANUAL_OTHER', 'Médecine manuelle — Autre prestation'),
                ],
                max_length=30,
            ),
        ),
        migrations.AlterField(
            model_name='prescriberconfig',
            name='category',
            field=models.CharField(
                choices=[
                    ('GENERAL_CONSULTATION', 'Médecine générale — Consultation'),
                    ('GENERAL_OTHER', 'Médecine générale — Autre prestation'),
                    ('MANUAL', 'Médecine manuelle'),
                    ('MANUAL_OSTEOPATHY', 'Médecine manuelle — Ostéopathie'),
                    ('MANUAL_OTHER', 'Médecine manuelle — Autre prestation'),
                ],
                max_length=30,
            ),
        ),
    ]
