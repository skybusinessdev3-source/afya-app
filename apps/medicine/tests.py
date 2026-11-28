from decimal import Decimal
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.patients.models import Patient
from .models import OsteopathyProgram, OsteopathySession


class OsteopathyProgramModelTests(TestCase):
    def setUp(self):
        self.patient = Patient.objects.create(
            last_name='TEST', first_name='OSTEOPATHIE', sex='M'
        )

    def test_remaining_sessions_are_calculated(self):
        program = OsteopathyProgram.objects.create(
            patient=self.patient,
            start_date=timezone.localdate(),
            sessions_prescribed=30,
            total_amount_usd=Decimal('900.00'),
            unit_price_usd=Decimal('30.00'),
        )
        self.assertEqual(program.sessions_remaining, 30)
        program.sessions_done = 20
        program.save()
        self.assertEqual(program.sessions_remaining, 10)

    def test_session_cannot_be_duplicated_on_same_day(self):
        program = OsteopathyProgram.objects.create(
            patient=self.patient,
            start_date=timezone.localdate(),
            sessions_prescribed=3,
            total_amount_usd=Decimal('90.00'),
            unit_price_usd=Decimal('30.00'),
        )
        OsteopathySession.objects.create(program=program, date=timezone.localdate())
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OsteopathySession.objects.create(program=program, date=timezone.localdate())
