"""Moteur commun et idempotent de répartition financière Afya."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

CENT = Decimal('0.01')
EXEMPT_COMPANIES = {'famille', 'privée', 'privee', 'privé', 'prive'}


def _is_company_patient(patient):
    company = getattr(patient, 'company', None)
    return bool(company and company.name.strip().casefold() not in EXEMPT_COMPANIES)


def _pct(amount, base):
    if not base:
        return Decimal('0')
    return (Decimal(amount or 0) * 100 / Decimal(base)).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)


def _round(value):
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def _lines(invoice):
    """Retourne les prestations facturées, avec leurs parts figées."""
    from apps.laboratory.models import LaboratoryRecord
    from apps.medicine.models import MedicineRecord
    from apps.home_care.models import HomeCareService, get_active_home_care_split

    lines = []
    for r in invoice.lab_records.select_related('prescriber').all():
        base = Decimal(r.amount_usd or 0)
        prescriber = r.prescriber_name or (str(r.prescriber) if r.prescriber_id else 'Prescripteur non renseigné')
        lines.append({'module': 'laboratory', 'id': r.pk, 'base': base,
                      'shares': [( 'PRESCRIBER', prescriber, Decimal(r.prescriber_amount_usd or 0)),
                                 ('LAB_TEAM', 'Équipe laboratoire', Decimal(r.lab_team_amount_usd or 0)),
                                 ('CENTER', 'CRF-MK', Decimal(r.center_amount_usd or 0))]})
    for r in invoice.medicine_records.select_related('prescriber').all():
        base = Decimal(r.amount_usd or 0)
        prescriber = r.prescriber_name or (str(r.prescriber) if r.prescriber_id else 'Prescripteur non renseigné')
        lines.append({'module': 'medicine', 'id': r.pk, 'base': base,
                      'shares': [('PRESCRIBER', prescriber, Decimal(r.prescriber_amount_usd or 0)),
                                 ('CENTER', 'CRF-MK', Decimal(r.center_amount_usd or 0))]})
    for r in invoice.home_care_services.select_related('doctor').all():
        base = Decimal(invoice.amount_usd or 0)
        doctor_pct, center_pct = get_active_home_care_split(r.service_type)
        doctor_amount = _round(base * Decimal(doctor_pct) / 100)
        lines.append({'module': 'home_care', 'id': r.pk, 'base': base,
                      'shares': [('DOCTOR', str(r.doctor) if r.doctor_id else 'Médecin non renseigné', doctor_amount),
                                 ('CENTER', 'CRF-MK', base - doctor_amount)]})
    return [x for x in lines if x['base'] > 0]


def sync_invoice_distributions(invoice_or_id):
    """Entreprises : parts opérationnelles sur facture, centre à l’encaissement. Privés : toutes les parts sur paiement."""
    from apps.finance.models import Invoice, Payment, DistributionEntry

    invoice_id = getattr(invoice_or_id, 'pk', invoice_or_id)
    try:
        invoice = (Invoice.objects.select_related('patient__company')
                   .prefetch_related('lab_records', 'medicine_records', 'home_care_services', 'payments')
                   .get(pk=invoice_id))
    except Invoice.DoesNotExist:
        return 0
    if invoice.status == Invoice.Status.CANCELLED:
        return DistributionEntry.objects.filter(invoice=invoice, is_active=True).update(is_active=False)
    # Un paiement annulé ne doit plus alimenter les rapports. Les écritures
    # actives des autres paiements restent immuables.
    DistributionEntry.objects.filter(invoice=invoice, payment__status=Payment.Status.CANCELLED, is_active=True).update(is_active=False)
    lines = _lines(invoice)
    if not lines:
        return 0

    company_advance = _is_company_patient(invoice.patient)
    created = 0

    def write(line, role, beneficiary, basis, base_amount, percentage, amount, payment=None):
        nonlocal created
        if amount <= 0:
            return
        if basis == DistributionEntry.Basis.INVOICE:
            key = f"invoice:{invoice.pk}:{line['module']}:{line['id']}:{role}"
        else:
            key = f"payment:{payment.pk}:{line['module']}:{line['id']}:{role}"
        _, was_created = DistributionEntry.objects.get_or_create(
            idempotency_key=key,
            defaults={
                'invoice': invoice, 'payment': payment,
                'module': line['module'], 'source_id': line['id'],
                'role': role, 'beneficiary_name': beneficiary,
                'basis': basis, 'base_amount_usd': _round(base_amount),
                'percentage': percentage, 'amount_usd': _round(amount),
                'is_company_advance': company_advance,
                'date': invoice.date if payment is None else payment.date,
            })
        created += int(was_created)

    if company_advance:
        # L'entreprise n'a pas encore payé : le centre avance les parts
        # opérationnelles (prescripteur, équipe, médecin), mais ne comptabilise
        # jamais sa propre part sur une simple facture.
        # Désactive les anciennes écritures CENTER/INVOICE erronées.
        DistributionEntry.objects.filter(
            invoice=invoice, basis=DistributionEntry.Basis.INVOICE,
            role=DistributionEntry.Role.CENTER, is_active=True
        ).update(is_active=False)
        for line in lines:
            for role, beneficiary, share in line['shares']:
                if role == DistributionEntry.Role.CENTER:
                    continue
                write(line, role, beneficiary, DistributionEntry.Basis.INVOICE,
                      line['base'], _pct(share, line['base']), share)

    valid_payments = invoice.payments.filter(status=Payment.Status.VALID).order_by('date', 'pk')
    total_base = sum((line['base'] for line in lines), Decimal('0'))
    cumulative_paid = Decimal('0')
    for payment in valid_payments:
        raw_paid = Decimal(payment.amount_usd or 0)
        paid = min(raw_paid, max(Decimal(invoice.amount_usd or 0) - cumulative_paid, Decimal('0')))
        cumulative_paid += raw_paid
        if paid <= 0 or total_base <= 0:
            continue
        allocated_so_far = Decimal('0')
        for index, line in enumerate(lines):
            allocated_base = (_round(paid - allocated_so_far) if index == len(lines) - 1
                              else _round(paid * line['base'] / total_base))
            allocated_so_far += allocated_base
            # Les soins à domicile disposent déjà d'un split par paiement,
            # qui conserve exactement le taux appliqué lors de l'encaissement.
            if line['module'] == 'home_care':
                from apps.home_care.models import HomeCarePaymentSplit
                split = HomeCarePaymentSplit.objects.filter(payment=payment).first()
                if split:
                    factor = paid / raw_paid if raw_paid > 0 else Decimal('0')
                    doctor_amount = _round(Decimal(split.doctor_amount_usd or 0) * factor)
                    center_amount = _round(Decimal(split.center_amount_usd or 0) * factor)
                    if doctor_amount + center_amount != paid:
                        center_amount = paid - doctor_amount
                    payment_roles = (
                        (('CENTER', 'CRF-MK', center_amount),)
                        if company_advance else
                        (('DOCTOR', line['shares'][0][1], doctor_amount),
                         ('CENTER', 'CRF-MK', center_amount))
                    )
                    for role, beneficiary, amount in payment_roles:
                        pct = _pct(amount, paid)
                        write(line, role, beneficiary, DistributionEntry.Basis.PAYMENT,
                              paid, pct, amount, payment)
                    continue
            for role, beneficiary, full_share in line['shares']:
                # Entreprise : les parts opérationnelles sont déjà avancées
                # sur facture. Seule la part du centre naît à l'encaissement.
                if company_advance and role != DistributionEntry.Role.CENTER:
                    continue
                pct = _pct(full_share, line['base'])
                amount = _round(allocated_base * pct / 100)
                write(line, role, beneficiary, DistributionEntry.Basis.PAYMENT,
                      allocated_base, pct, amount, payment)
    return created


def recorded_share(module, source_id, role='PRESCRIBER'):
    """Somme historisée d'une part ; None signifie aucune écriture historique."""
    from apps.finance.models import DistributionEntry
    qs = DistributionEntry.objects.filter(module=module, source_id=source_id, role=role, is_active=True)
    if not qs.exists():
        return None
    return qs.aggregate_total if hasattr(qs, 'aggregate_total') else sum(
        (x.amount_usd for x in qs), Decimal('0'))


def schedule_invoice_sync(invoice_id):
    if invoice_id:
        transaction.on_commit(lambda: sync_invoice_distributions(invoice_id))
