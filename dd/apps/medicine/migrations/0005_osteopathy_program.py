# Generated for osteopathy program tracking.
import django.utils.timezone
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0002_alter_registrationcode_role_alter_user_role'),
        ('finance', '0002_invoice_debt_tracked'),
        ('medicine', '0004_medicinerecord_prescriber_paid'),
        ('patients', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='OsteopathyProgram',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('start_date', models.DateField(default=django.utils.timezone.localdate)),
                ('sessions_prescribed', models.PositiveIntegerField()),
                ('sessions_done', models.PositiveIntegerField(default=0)),
                ('total_amount_usd', models.DecimalField(decimal_places=2, max_digits=12)),
                ('unit_price_usd', models.DecimalField(decimal_places=2, max_digits=12)),
                ('is_active', models.BooleanField(default=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='accounts.user')),
                ('invoice', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='osteopathy_programs', to='finance.invoice')),
                ('patient', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='osteopathy_programs', to='patients.patient')),
            ],
            options={'ordering': ['-start_date', '-pk']},
        ),
        migrations.AddConstraint(
            model_name='osteopathyprogram',
            constraint=models.CheckConstraint(condition=models.Q(('sessions_prescribed__gt', 0)), name='osteopathy_prescribed_gt_zero'),
        ),
        migrations.AddConstraint(
            model_name='osteopathyprogram',
            constraint=models.CheckConstraint(condition=models.Q(('total_amount_usd__gt', 0)), name='osteopathy_total_gt_zero'),
        ),
        migrations.CreateModel(
            name='OsteopathySession',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('date', models.DateField(default=django.utils.timezone.localdate)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='accounts.user')),
                ('program', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='sessions', to='medicine.osteopathyprogram')),
            ],
            options={'ordering': ['date', 'pk']},
        ),
        migrations.AddConstraint(
            model_name='osteopathysession',
            constraint=models.UniqueConstraint(fields=('program', 'date'), name='unique_osteopathy_program_session_date'),
        ),
    ]
