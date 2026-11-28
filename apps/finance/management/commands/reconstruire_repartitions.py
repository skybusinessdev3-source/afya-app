from django.core.management.base import BaseCommand
from django.db import transaction

from apps.finance.models import Invoice
from apps.finance.distribution import sync_invoice_distributions


class Command(BaseCommand):
    help = "Construit les écritures historisées de répartition pour les factures existantes."

    def handle(self, *args, **options):
        total = 0
        invoices = Invoice.objects.exclude(status=Invoice.Status.CANCELLED).order_by('pk')
        count = invoices.count()
        for index, invoice in enumerate(invoices.iterator(), 1):
            with transaction.atomic():
                total += sync_invoice_distributions(invoice.pk)
            if index % 100 == 0:
                self.stdout.write(f"{index}/{count} factures traitées…")
        self.stdout.write(self.style.SUCCESS(
            f"Terminé : {count} factures parcourues, {total} écritures de répartition créées."))
