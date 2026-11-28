from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.finance.models import Invoice
from apps.settings_app.models import ExchangeRate


class CurrencyConversionTests(TestCase):
    def create_rate(self, value):
        return ExchangeRate.objects.create(
            currency_from=ExchangeRate.USD,
            currency_to=ExchangeRate.FC,
            rate=Decimal(value),
            effective_from=timezone.now(),
            is_active=True,
        )

    def test_usd_amount_is_not_converted(self):
        invoice = Invoice.objects.create(
            label="Test USD", amount_original=Decimal("12.50"), currency_original="USD"
        )
        self.assertEqual(invoice.rate_used, Decimal("1"))
        self.assertEqual(invoice.amount_usd, Decimal("12.50"))

    def test_fc_amount_uses_current_rate_and_rounds_half_up(self):
        self.create_rate("2500.0000")
        invoice = Invoice.objects.create(
            label="Test FC", amount_original=Decimal("31250"), currency_original="FC"
        )
        self.assertEqual(invoice.rate_used, Decimal("2500.0000"))
        self.assertEqual(invoice.amount_usd, Decimal("12.50"))

    def test_existing_transaction_keeps_historical_rate_after_edit(self):
        self.create_rate("2500.0000")
        invoice = Invoice.objects.create(
            label="Historique", amount_original=Decimal("25000"), currency_original="FC"
        )
        self.create_rate("3000.0000")
        invoice.amount_original = Decimal("50000")
        invoice.save()
        invoice.refresh_from_db()
        self.assertEqual(invoice.rate_used, Decimal("2500.0000"))
        self.assertEqual(invoice.amount_usd, Decimal("20.00"))

    def test_unsupported_currency_is_rejected(self):
        invoice = Invoice(label="Devise invalide", amount_original=Decimal("10"), currency_original="EUR")
        with self.assertRaises(ValidationError):
            invoice.save()

    def test_existing_transaction_cannot_change_currency(self):
        invoice = Invoice.objects.create(
            label="Devise figée", amount_original=Decimal("10"), currency_original="USD"
        )
        invoice.currency_original = "FC"
        with self.assertRaises(ValidationError):
            invoice.save()
