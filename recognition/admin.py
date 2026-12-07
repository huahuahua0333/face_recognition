"""后台管理注册。"""
from django.contrib import admin

from .models import Person, RecognitionRecord


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    list_display = ("name", "employee_id", "encoding_dim", "created_at")
    search_fields = ("name", "employee_id")
    readonly_fields = ("encoding_dim", "created_at", "updated_at")


@admin.register(RecognitionRecord)
class RecognitionRecordAdmin(admin.ModelAdmin):
    list_display = ("created_at", "status", "person", "distance", "operator")
    list_filter = ("status", "created_at")
    search_fields = ("person__name", "person__employee_id", "message")
    readonly_fields = ("person", "operator", "status", "distance", "message", "snapshot", "created_at")
