from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.accounts.models import User
from apps.settings_app.models import ExchangeRate, Staff
from apps.patients.models import Patient

DEFAULT_RATE = Decimal('2250')  # taux de secours si aucun taux configuré (1$ = 2250 FC)


def get_current_rate() -> Decimal:
    """Taux actif en base, sinon taux par défaut du cahier des charges."""
    rate = ExchangeRate.current_rate(ExchangeRate.USD, ExchangeRate.FC)
    return rate if rate is not None else DEFAULT_RATE


class CurrencyAmountMixin(models.Model):
    """
    Tout objet 'possédant un montant' hérite de ça :
    l'historique financier est figé au moment de l'enregistrement.
    """
    class Currencies(models.TextChoices):
        USD = 'USD', 'Dollar ($)'
        FC = 'FC', 'Franc congolais (FC)'

    REFERENCE_CURRENCY = Currencies.USD  # la comptabilité interne est en $

    amount_original = models.DecimalField(max_digits=14, decimal_places=2, verbose_name="Montant")
    currency_original = models.CharField(max_length=3, choices=Currencies.choices, default=Currencies.USD)
    rate_used = models.DecimalField(max_digits=12, decimal_places=4, editable=False,
                                    verbose_name="Taux utilisé")
    amount_usd = models.DecimalField(max_digits=14, decimal_places=2, editable=False,
                                     verbose_name="Montant ($)")

    class Meta:
        abstract = True

    def calculate_usd(self, rate=None):
        """Calcule le montant comptable USD avec arrondi monétaire explicite."""
        if self.currency_original not in self.Currencies.values:
            raise ValidationError({"currency_original": "Devise non prise en charge (USD ou FC uniquement)."})
        try:
            amount = Decimal(str(self.amount_original))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError({"amount_original": "Montant invalide."})
        if not amount.is_finite() or amount <= 0:
            raise ValidationError({"amount_original": "Le montant doit être strictement positif."})
        if self.currency_original == self.Currencies.USD:
            return Decimal('1'), amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        conversion_rate = Decimal(str(rate if rate is not None else get_current_rate()))
        if not conversion_rate.is_finite() or conversion_rate <= 0:
            raise ValidationError("Le taux de change doit être strictement positif.")
        return conversion_rate, (amount / conversion_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    def save(self, *args, **kwargs):
        # Le taux est figé à la création. Si le montant est corrigé ensuite,
        # recalculer sa contre-valeur avec CE taux historique, jamais le taux du jour.
        update_fields = kwargs.get('update_fields')
        if self._state.adding:
            if self.rate_used is None or self.amount_usd is None:
                self.rate_used, self.amount_usd = self.calculate_usd(
                    rate=getattr(self, '_conversion_rate', None)
                )
        else:
            fields = set(update_fields) if update_fields is not None else None
            if fields is None or fields.intersection({'amount_original', 'currency_original'}):
                original = type(self).objects.only('currency_original').get(pk=self.pk)
                if original.currency_original != self.currency_original:
                    raise ValidationError({
                        'currency_original': 'La devise d’une transaction existante ne peut pas être changée. '
                                             'Annulez-la puis créez une nouvelle opération.'
                    })
                historical_rate = self.rate_used if self.currency_original == self.Currencies.FC else Decimal('1')
                self.rate_used, self.amount_usd = self.calculate_usd(rate=historical_rate)
                if fields is not None:
                    kwargs['update_fields'] = fields.union({'rate_used', 'amount_usd'})
        super().save(*args, **kwargs)


class Invoice(TimeStampedModel, CurrencyAmountMixin):
    """Facture — montant dû par un patient (ou générique si patient=None)."""

    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Ouverte'
        PARTIALLY_PAID = 'PARTIALLY_PAID', 'Partiellement payée'
        PAID = 'PAID', 'Soldée'
        CANCELLED = 'CANCELLED', 'Annulée'

    reference = models.CharField(max_length=30, unique=True, editable=False)
    patient = models.ForeignKey(Patient, null=True, blank=True, on_delete=models.PROTECT,
                                related_name='invoices')
    label = models.CharField(max_length=255, verbose_name="Libellé")  # ex: "Séances kiné x5"
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    date = models.DateField(default=timezone.localdate)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    cancelled_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='cancelled_invoices')
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)
    # Créance (solde restant dû) : None = pas encore décidé, True = stockée
    # dans les créances, False = refusée (toutes les créances ne sont pas importantes)
    debt_tracked = models.BooleanField(null=True, blank=True, default=None,
                                       verbose_name="Créance stockée")

    class Meta:
        ordering = ['-date']

    def save(self, *args, **kwargs):
        if not self.reference:
            date_part = (self.date or timezone.localdate()).strftime('%Y%m%d')
            count = Invoice.objects.filter(reference__startswith=f'FAC-{date_part}').count()
            self.reference = f'FAC-{date_part}-{count + 1:03d}'
        super().save(*args, **kwargs)

    @property
    def amount_paid_usd(self):
        return sum((p.amount_usd for p in self.payments.filter(status=Payment.Status.VALID)), Decimal('0.00'))

    @property
    def balance_usd(self):
        return self.amount_usd - self.amount_paid_usd

    def delete(self, *args, **kwargs):
        raise ValidationError("Une facture ne se supprime pas — utilisez cancel().")

    def cancel(self, user, reason):
        if self.status == self.Status.CANCELLED:
            raise ValidationError("Facture déjà annulée.")
        self.status = self.Status.CANCELLED
        self.cancelled_by = user
        self.cancelled_at = timezone.now()
        self.cancel_reason = reason
        self.save()
        from apps.finance.distribution import schedule_invoice_sync
        schedule_invoice_sync(self.pk)
        # → log_event() est géré par les vues de facturation/services

    def __str__(self):
        return f"{self.reference} — {self.patient or 'Générique'} ({self.get_status_display()})"


class Payment(TimeStampedModel, CurrencyAmountMixin):
    """Paiement reçu — lié à une facture (ou versement global si facture=None)."""

    class Status(models.TextChoices):
        VALID = 'VALID', 'Valide'
        CANCELLED = 'CANCELLED', 'Annulé'

    class Methods(models.TextChoices):
        CASH = 'CASH', 'Espèces'
        MOBILE_MONEY = 'MOBILE_MONEY', 'Mobile Money'
        BANK = 'BANK', 'Virement bancaire'

    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.PROTECT,
                                related_name='payments')
    method = models.CharField(max_length=20, choices=Methods.choices, default=Methods.CASH)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.VALID)
    date = models.DateField(default=timezone.localdate)
    received_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='payments_received')
    cancelled_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='cancelled_payments')
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)

    def clean(self):
        if self.invoice and self.invoice.status == Invoice.Status.CANCELLED:
            raise ValidationError("Impossible de payer une facture annulée.")

    def delete(self, *args, **kwargs):
        raise ValidationError("Un paiement ne se supprime pas — utilisez cancel().")

    def cancel(self, user, reason):
        if self.status == self.Status.CANCELLED:
            raise ValidationError("Paiement déjà annulé.")
        self.status = self.Status.CANCELLED
        self.cancelled_by = user
        self.cancelled_at = timezone.now()
        self.cancel_reason = reason
        self.save()

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Mise à jour automatique du statut de la facture
        if self.invoice:
            inv = self.invoice
            if inv.balance_usd <= 0:
                inv.status = Invoice.Status.PAID
            else:
                inv.status = Invoice.Status.PARTIALLY_PAID
            if inv.amount_paid_usd == 0:
                inv.status = Invoice.Status.OPEN
            inv.save(update_fields=['status'])
            # Crée les écritures après que toutes les lignes de la transaction sont enregistrées.
            from apps.finance.distribution import schedule_invoice_sync
            schedule_invoice_sync(inv.pk)

    def __str__(self):
        return f"Paiement {self.amount_original} {self.currency_original} ({self.date:%d/%m/%Y})"


def ratio_paye(invoice):
    """Ratio réellement encaissé d'une facture (0 → 1).

    RÈGLE COMPTABLE : toutes les parts (prescripteur, équipe labo, centre)
    se calculent sur l'argent ENCAISSÉ, jamais sur le montant facturé.
    Une facture non payée ne génère aucune part ; un paiement partiel
    génère des parts proportionnelles ; une facture soldée → parts complètes.
    """
    if invoice is None or not invoice.amount_usd or invoice.amount_usd <= 0:
        return Decimal('0')
    ratio = invoice.amount_paid_usd / invoice.amount_usd
    return min(max(ratio, Decimal('0')), Decimal('1'))


class Expense(TimeStampedModel, CurrencyAmountMixin):
    """Dépense : transport cleaner, A.G, poubelle, autre..."""

    label = models.CharField(max_length=150, verbose_name="Libellé")
    person = models.ForeignKey(Staff, null=True, blank=True, on_delete=models.SET_NULL,
                               verbose_name="Personne concernée")
    person_other = models.CharField(max_length=100, blank=True, verbose_name="Autre personne")
    date = models.DateField(default=timezone.localdate)
    observation = models.TextField(blank=True)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"{self.label} — {self.amount_original} {self.currency_original}"


class Debt(TimeStampedModel):
    """
    Dette d'un patient envers le centre.
    Source : solde impayé d'une facture. remaining_usd mis à jour par les paiements.
    """
    class Status(models.TextChoices):
        OPEN = 'OPEN', 'En cours'
        SETTLED = 'SETTLED', 'Soldée'
        WAIVED = 'WAIVED', 'Abandonnée'

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='debts')
    invoice = models.OneToOneField(Invoice, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='debt')
    amount_usd = models.DecimalField(max_digits=14, decimal_places=2, verbose_name="Montant initial ($)")
    remaining_usd = models.DecimalField(max_digits=14, decimal_places=2, verbose_name="Reste dû ($)")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)

    def __str__(self):
        return f"Dette {self.patient} — reste: {self.remaining_usd}$"

class DistributionEntry(TimeStampedModel):
    """Écriture historisée de répartition d'une prestation.

    Une écriture entreprise est calculée sur la facture dès l'acte.
    Une écriture privée est créée pour chaque paiement réellement encaissé.
    Les taux et montants sont figés pour préserver l'historique.
    """
    class Basis(models.TextChoices):
        INVOICE = 'INVOICE', 'Montant facturé (avance entreprise)'
        PAYMENT = 'PAYMENT', 'Montant payé (patient privé)'

    class Role(models.TextChoices):
        PRESCRIBER = 'PRESCRIBER', 'Prescripteur'
        LAB_TEAM = 'LAB_TEAM', 'Équipe laboratoire'
        DOCTOR = 'DOCTOR', 'Médecin traitant'
        CENTER = 'CENTER', 'Centre'

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='distribution_entries')
    payment = models.ForeignKey(Payment, null=True, blank=True, on_delete=models.PROTECT,
                                related_name='distribution_entries')
    module = models.CharField(max_length=40)
    source_id = models.PositiveBigIntegerField()
    role = models.CharField(max_length=20, choices=Role.choices)
    beneficiary_name = models.CharField(max_length=180, blank=True)
    basis = models.CharField(max_length=10, choices=Basis.choices)
    base_amount_usd = models.DecimalField(max_digits=14, decimal_places=2)
    percentage = models.DecimalField(max_digits=7, decimal_places=4)
    amount_usd = models.DecimalField(max_digits=14, decimal_places=2)
    is_company_advance = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    date = models.DateField(default=timezone.localdate)
    idempotency_key = models.CharField(max_length=180, unique=True)

    class Meta:
        ordering = ['date', 'id']
        indexes = [models.Index(fields=['module', 'source_id', 'role'], name='finance_dist_module_source_idx'),
                   models.Index(fields=['date', 'beneficiary_name'], name='finance_dist_date_benef_idx')]

    def __str__(self):
        return f"{self.module} #{self.source_id} — {self.beneficiary_name}: {self.amount_usd}$"
