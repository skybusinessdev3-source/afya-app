from django.contrib import admin
from .models import MedicineRecord, OsteopathyProgram, OsteopathySession


@admin.register(MedicineRecord)
class MedicineRecordAdmin(admin.ModelAdmin):
    list_display = ('date', 'patient', 'category', 'prescriber_name', 'amount_original',
                    'currency_original', 'prescriber_amount_usd', 'center_amount_usd', 'status')
    list_filter = ('category', 'status', 'date')
    search_fields = ('patient__last_name', 'patient__first_name', 'prescriber_name')
    date_hierarchy = 'date'

@admin.register(OsteopathyProgram)
class OsteopathyProgramAdmin(admin.ModelAdmin):
    list_display = ('start_date', 'patient', 'sessions_prescribed', 'sessions_done',
                    'total_amount_usd', 'unit_price_usd', 'is_active')
    list_filter = ('is_active', 'start_date')
    search_fields = ('patient__last_name', 'patient__first_name')


@admin.register(OsteopathySession)
class OsteopathySessionAdmin(admin.ModelAdmin):
    list_display = ('date', 'program', 'created_by')
    list_filter = ('date',)
    search_fields = ('program__patient__last_name', 'program__patient__first_name')
