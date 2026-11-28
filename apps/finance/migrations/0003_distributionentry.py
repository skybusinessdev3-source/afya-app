from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('finance', '0002_invoice_debt_tracked')]

    operations = [
        migrations.CreateModel(
            name='DistributionEntry',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('module', models.CharField(max_length=40)),
                ('source_id', models.PositiveBigIntegerField()),
                ('role', models.CharField(choices=[('PRESCRIBER', 'Prescripteur'), ('LAB_TEAM', 'Équipe laboratoire'), ('DOCTOR', 'Médecin traitant'), ('CENTER', 'Centre')], max_length=20)),
                ('beneficiary_name', models.CharField(blank=True, max_length=180)),
                ('basis', models.CharField(choices=[('INVOICE', 'Montant facturé (avance entreprise)'), ('PAYMENT', 'Montant payé (patient privé)')], max_length=10)),
                ('base_amount_usd', models.DecimalField(decimal_places=2, max_digits=14)),
                ('percentage', models.DecimalField(decimal_places=4, max_digits=7)),
                ('amount_usd', models.DecimalField(decimal_places=2, max_digits=14)),
                ('is_company_advance', models.BooleanField(default=False)),
                ('is_active', models.BooleanField(db_index=True, default=True)),
                ('date', models.DateField(default=django.utils.timezone.localdate)),
                ('idempotency_key', models.CharField(max_length=180, unique=True)),
                ('invoice', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='distribution_entries', to='finance.invoice')),
                ('payment', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='distribution_entries', to='finance.payment')),
            ],
            options={'ordering': ['date', 'id']},
        ),
        migrations.AddIndex(model_name='distributionentry', index=models.Index(fields=['module', 'source_id', 'role'], name='finance_dist_module_source_idx')),
        migrations.AddIndex(model_name='distributionentry', index=models.Index(fields=['date', 'beneficiary_name'], name='finance_dist_date_benef_idx')),
    ]
