import json
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.models import AuditLog
from apps.audit.utils import log_event
from apps.core.utils import can_backdate, parse_operation_date
from apps.finance.models import Invoice, Payment, ratio_paye, get_current_rate
from apps.finance.views import _creance_info
from apps.patients.models import Patient
from apps.reports.services import _ratio_part
from apps.settings_app.models import MedicineSplitConfig, PrescriberConfig, Staff
from .models import MedicineRecord, OsteopathyProgram, OsteopathySession


def get_client_ip(request):
    x = request.META.get('HTTP_X_FORWARDED_FOR')
    return x.split(',')[0] if x else request.META.get('REMOTE_ADDR')


def _page(request, categories, title):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    records = list(MedicineRecord.objects.filter(
        category__in=categories, date__gte=month_start
    ).select_related('patient', 'patient__company', 'invoice').prefetch_related('invoice__payments').order_by('-date'))

    # Séances d'ostéopathie : elles sont stockées dans OsteopathySession,
    # pas dans MedicineRecord. Les afficher séparément dans le tableau manuel.
    osteo_sessions = []
    if 'MANUAL' in categories:
        osteo_sessions = list(OsteopathySession.objects.filter(
            date__gte=month_start, date__lte=today
        ).select_related('program', 'program__patient', 'program__patient__company', 'program__invoice').prefetch_related('program__invoice__payments').order_by('-date', '-pk'))
        # Répartition du programme : base = montant global facturé, jamais tarif unitaire.
        from .models import get_active_medicine_split
        for session in osteo_sessions:
            program = session.program
            cfg = MedicineSplitConfig.objects.filter(
                category=MedicineSplitConfig.Categories.MANUAL_OSTEOPATHY,
                is_active=True,
                effective_from__date__lte=session.date,
            ).order_by('-effective_from').first()
            if cfg is None:
                cfg = MedicineSplitConfig.objects.filter(
                    category=MedicineSplitConfig.Categories.MANUAL,
                    is_active=True,
                    effective_from__date__lte=session.date,
                ).order_by('-effective_from').first()
            if cfg:
                prescriber_pct, center_pct = cfg.prescriber_pct, cfg.center_pct
            else:
                prescriber_pct, center_pct = get_active_medicine_split(
                    MedicineSplitConfig.Categories.MANUAL_OSTEOPATHY
                )
            total = program.total_amount_usd or Decimal('0')
            prescriber_gross = (total * prescriber_pct / Decimal('100')).quantize(Decimal('0.01'))
            center_gross = (total * center_pct / Decimal('100')).quantize(Decimal('0.01'))
            paid_ratio = ratio_paye(program.invoice)
            session.billed_amount_usd = total
            session.unit_amount_usd = program.unit_price_usd or Decimal('0')
            session.prescriber_name_display = '—'
            session.part_presc_paye = (
                prescriber_gross * _ratio_part(program)
            ).quantize(Decimal('0.01'))
            session.part_centre_paye = (center_gross * paid_ratio).quantize(Decimal('0.01'))

    # Parts centre sur l'ENCAISSÉ (prorata du paiement de la facture) ;
    # part prescripteur à 100% pour les entreprises partenaires (le centre avance).
    for r in records:
        rt = ratio_paye(r.invoice)
        r.part_presc_paye = (r.prescriber_amount_usd * _ratio_part(r)).quantize(Decimal('0.01'))
        r.part_centre_paye = (r.center_amount_usd * rt).quantize(Decimal('0.01'))

    pcts = {}
    for cat in categories:
        cfg = MedicineSplitConfig.objects.filter(category=cat, is_active=True).first()
        pcts[cat] = float(cfg.prescriber_pct) if cfg else 0

    # Médecins du centre (docteurs de préférence, sinon tout le personnel actif)
    medecins = Staff.objects.filter(is_active=True, title=Staff.Titles.DOCTOR)
    if not medecins.exists():
        medecins = Staff.objects.filter(is_active=True)

    # Configs individuelles par médecin — pour l'aperçu JS
    configs_medecins = {}
    for cfg in PrescriberConfig.objects.filter(is_active=True):
        configs_medecins.setdefault(cfg.staff_id, {})[cfg.category] = {
            'tariff': float(cfg.tariff_usd), 'pct': float(cfg.prescriber_pct),
        }

    # Parts prescripteur pas encore marquées « versées » (mois affiché)
    parts_attente = [r for r in records
                     if r.prescriber_amount_usd > 0 and not r.prescriber_paid]

    return render(request, 'medicine/index.html', {
        'page_title': title,
        'month_label': today.strftime('%B %Y'),
        'today': today,
        'taux': get_current_rate(),
        'can_backdate': can_backdate(request.user),
        'categories': MedicineSplitConfig.Categories,
        'allowed': [c for c in MedicineSplitConfig.Categories.values if c in categories],
        'pcts': pcts,
        'medecins': medecins,
        'configs_medecins': json.dumps(configs_medecins),
        'records': records,
        'osteo_sessions': osteo_sessions,
        'parts_attente_count': len(parts_attente),
        'parts_attente_total': sum((r.part_presc_paye for r in parts_attente), Decimal('0')),
        'totals': {
            'billed': sum(r.amount_usd for r in records) + sum(
                (p.total_amount_usd for p in {s.program_id: s.program for s in osteo_sessions}.values()),
                Decimal('0')
            ),
            'prescriber': sum((r.part_presc_paye for r in records), Decimal('0')) + sum(
                (s.part_presc_paye for s in {s.program_id: s for s in osteo_sessions}.values()),
                Decimal('0')
            ),
            'center': sum((r.part_centre_paye for r in records), Decimal('0')) + sum(
                (s.part_centre_paye for s in {s.program_id: s for s in osteo_sessions}.values()),
                Decimal('0')
            ),
        },
    })


@login_required
def general_page(request):
    return _page(request, ['GENERAL_CONSULTATION', 'GENERAL_OTHER'], 'Médecine générale')


@login_required
def manual_page(request):
    return _page(request, ['MANUAL', 'MANUAL_OTHER'], 'Médecine manuelle')


@login_required
@require_POST
@transaction.atomic
def record_create(request):
    """Prestation médecine + facture + paiement éventuel (splits figés par le modèle)."""
    try:
        data = json.loads(request.body)
        patient = Patient.objects.get(pk=data['patient_id'], is_active=True)
        amount = Decimal(str(data.get('amount', '0')))
        if amount <= 0:
            return JsonResponse({'success': False, 'message': "Montant invalide."}, status=400)

        # Date d'opération (saisie différée — réservée aux responsables)
        op_date, err = parse_operation_date(request.user, data.get('date'))
        if err:
            return JsonResponse({'success': False, 'message': err}, status=403)

        currency = data.get('currency', 'USD')

        # Médecin du centre (Staff) — sinon nom libre (prescripteur externe)
        prescriber = None
        prescriber_id = data.get('prescriber_id') or None
        if prescriber_id:
            try:
                prescriber = Staff.objects.get(pk=int(prescriber_id), is_active=True)
            except (Staff.DoesNotExist, TypeError, ValueError):
                return JsonResponse({'success': False, 'message': "Médecin introuvable."}, status=404)
        prescriber_name = str(prescriber) if prescriber else data.get('prescriber_name', '').strip()

        # Le prescripteur peut avoir déjà reçu sa part le jour même (case à cocher)
        part_deja_versee = bool(data.get('prescriber_paid'))
        record = MedicineRecord.objects.create(
            patient=patient,
            category=data['category'],
            date=op_date,
            prescriber=prescriber,
            prescriber_name=prescriber_name,
            prestation_other=data.get('prestation_other', '').strip(),
            amount_original=amount,
            currency_original=currency,
            status=MedicineRecord.Status.DONE,
            prescriber_paid=part_deja_versee,
            prescriber_paid_on=op_date if part_deja_versee else None,
            observation=data.get('observation', ''),
            created_by=request.user,
        )
        log_event(user=request.user, action=AuditLog.Actions.CREATE,
                  module='medicine', obj=record, ip_address=get_client_ip(request))

        invoice = Invoice.objects.create(
            patient=patient,
            label=f"{record.get_category_display()}"
                  + (f" ({record.prestation_other})" if record.prestation_other else "")
                  + f" — {record.date:%d/%m/%Y}",
            amount_original=amount,
            currency_original=currency,
            date=op_date,
            created_by=request.user,
        )
        record.invoice = invoice
        record.save(update_fields=['invoice'])
        log_event(user=request.user, action=AuditLog.Actions.CREATE,
                  module='finance', obj=invoice, ip_address=get_client_ip(request))

        # --- Paiements éventuels — 1 ou 2 devises (paiement mixte $ + FC) ---
        cur1 = data.get('paid_currency', currency)
        paiements = [
            (Decimal(str(data.get('amount_paid', '0') or '0')), cur1),
            (Decimal(str(data.get('amount_paid2', '0') or '0')),
             data.get('paid_currency2') or ('FC' if cur1 == 'USD' else 'USD')),
        ]
        paiements = [(a, c) for a, c in paiements if a > 0]
        for amount_paid, cur in paiements:
            payment = Payment.objects.create(
                invoice=invoice,
                amount_original=amount_paid,
                currency_original=cur,
                date=op_date,
                received_by=request.user,
            )
            log_event(user=request.user, action=AuditLog.Actions.CREATE,
                      module='finance', obj=payment, ip_address=get_client_ip(request))

        return JsonResponse({
            'success': True,
            'message': f"{record.get_category_display()} enregistrée pour {patient.full_name}.",
            'splits': {'prescriber': float(
                           record.prescriber_amount_usd * _ratio_part(record)),
                       'center': float(
                           record.center_amount_usd * ratio_paye(record.invoice))},
            'creance': _creance_info(invoice),
        })
    except (Patient.DoesNotExist, KeyError):
        return JsonResponse({'success': False, 'message': "Patient introuvable."}, status=404)
    except (InvalidOperation, ValueError):
        return JsonResponse({'success': False, 'message': "Données invalides."}, status=400)

@login_required
@require_POST
@transaction.atomic
def med_prescriber_paid(request):
    """Marque la part prescripteur d'une ou plusieurs prestations comme versée
    (ou non). Réservé aux responsables — c'est un mouvement de caisse."""
    if not can_backdate(request.user):
        return JsonResponse({'success': False,
                             'message': "Réservé aux responsables."}, status=403)
    try:
        data = json.loads(request.body)
        ids = [int(i) for i in data.get('ids', [])]
        paid = bool(data.get('paid', True))
        if not ids:
            return JsonResponse({'success': False,
                                 'message': "Aucune prestation visée."}, status=400)
        records = list(MedicineRecord.objects.filter(id__in=ids))
        if not records:
            return JsonResponse({'success': False,
                                 'message': "Prestations introuvables."}, status=404)
        today = timezone.localdate()
        for r in records:
            r.prescriber_paid = paid
            r.prescriber_paid_on = today if paid else None
            r.save(update_fields=['prescriber_paid', 'prescriber_paid_on'])
            log_event(user=request.user, action=AuditLog.Actions.UPDATE,
                      module='medicine', obj=r, ip_address=get_client_ip(request))
        return JsonResponse({
            'success': True,
            'message': (f"Part prescripteur marquée « versée » ({len(records)} prestation(s))."
                        if paid else
                        f"Part prescripteur remise « en attente » ({len(records)} prestation(s))."),
        })
    except (InvalidOperation, ValueError):
        return JsonResponse({'success': False, 'message': "Données invalides."}, status=400)


@login_required
@require_POST
@transaction.atomic
def osteopathy_program_create(request):
    """Crée le programme initial d'ostéopathie et sa facture."""
    try:
        data = json.loads(request.body)
        patient = Patient.objects.get(pk=data.get('patient_id'), is_active=True)
        prescribed = int(data.get('sessions_prescribed') or 0)
        amount = Decimal(str(data.get('total_amount') or '0'))
        currency = data.get('currency', 'USD')
        if prescribed <= 0 or amount <= 0 or currency not in ('USD', 'FC'):
            return JsonResponse({'success': False, 'message': 'Indiquez un nombre de séances et un montant total valides.'}, status=400)
        op_date, err = parse_operation_date(request.user, data.get('date'))
        if err:
            return JsonResponse({'success': False, 'message': err}, status=403)

        # Un seul programme actif à la fois : éviter les doubles inscriptions.
        if OsteopathyProgram.objects.filter(patient=patient, is_active=True).exists():
            return JsonResponse({'success': False, 'message': 'Ce patient possède déjà un programme d’ostéopathie actif. Enregistrez ses séances dans le programme existant.'}, status=409)

        invoice = Invoice.objects.create(
            patient=patient,
            label=f"Ostéopathie — programme de {prescribed} séances — {op_date:%d/%m/%Y}",
            amount_original=amount,
            currency_original=currency,
            date=op_date,
            created_by=request.user,
        )
        total_usd = invoice.amount_usd
        unit_usd = (total_usd / Decimal(prescribed)).quantize(Decimal('0.01'))
        program = OsteopathyProgram.objects.create(
            patient=patient, start_date=op_date,
            sessions_prescribed=prescribed, total_amount_usd=total_usd,
            unit_price_usd=unit_usd, invoice=invoice, created_by=request.user,
        )
        log_event(user=request.user, action=AuditLog.Actions.CREATE,
                  module='medicine', obj=program, ip_address=get_client_ip(request))
        return JsonResponse({'success': True, 'message': f'Programme créé : {prescribed} séances, {total_usd:.2f} $ au total.',
                             'program_id': program.pk, 'total_usd': str(total_usd),
                             'unit_usd': str(unit_usd)})
    except (Patient.DoesNotExist, KeyError):
        return JsonResponse({'success': False, 'message': 'Patient introuvable.'}, status=404)
    except (InvalidOperation, ValueError, TypeError):
        return JsonResponse({'success': False, 'message': 'Données invalides.'}, status=400)


@login_required
@require_POST
@transaction.atomic
def osteopathy_session_create(request):
    """Enregistre une séance dans le programme actif sans ressaisir prescription ni montant."""
    try:
        data = json.loads(request.body)
        program = OsteopathyProgram.objects.select_for_update().get(
            pk=data.get('program_id'), is_active=True)
        if program.sessions_done >= program.sessions_prescribed:
            return JsonResponse({'success': False, 'message': 'Toutes les séances prescrites ont déjà été réalisées.'}, status=409)
        op_date, err = parse_operation_date(request.user, data.get('date'))
        if err:
            return JsonResponse({'success': False, 'message': err}, status=403)
        if OsteopathySession.objects.filter(program=program, date=op_date).exists():
            return JsonResponse({'success': False, 'message': 'Une séance est déjà enregistrée pour ce programme à cette date.'}, status=409)
        session = OsteopathySession.objects.create(program=program, date=op_date, created_by=request.user)
        program.sessions_done = program.sessions.count()
        if program.sessions_done >= program.sessions_prescribed:
            program.is_active = False
        program.save(update_fields=['sessions_done', 'is_active', 'updated_at'])
        log_event(user=request.user, action=AuditLog.Actions.CREATE,
                  module='medicine', obj=session, ip_address=get_client_ip(request))
        return JsonResponse({'success': True,
            'message': f'Séance d’ostéopathie enregistrée. {program.sessions_done}/{program.sessions_prescribed} réalisées.',
            'sessions_done': program.sessions_done,
            'sessions_remaining': program.sessions_remaining})
    except OsteopathyProgram.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'Programme actif introuvable pour ce patient.'}, status=404)
    except (KeyError, ValueError, TypeError):
        return JsonResponse({'success': False, 'message': 'Données invalides.'}, status=400)


@login_required
def osteopathy_program_status(request):
    patient_id = request.GET.get('patient_id')
    if not patient_id:
        return JsonResponse({'success': False, 'message': 'Patient manquant.'}, status=400)
    program = OsteopathyProgram.objects.filter(patient_id=patient_id, is_active=True).select_related('patient').first()
    if not program:
        return JsonResponse({'success': True, 'has_program': False})
    return JsonResponse({'success': True, 'has_program': True, 'program': {
        'id': program.pk, 'patient': program.patient.full_name,
        'prescribed': program.sessions_prescribed, 'done': program.sessions_done,
        'remaining': program.sessions_remaining, 'total_usd': str(program.total_amount_usd),
        'unit_usd': str(program.unit_price_usd),
    }})
