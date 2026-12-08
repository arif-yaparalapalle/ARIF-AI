from django.contrib import admin
from .models import ChatMemory, PersonalMemory


@admin.register(ChatMemory)
class ChatMemoryAdmin(admin.ModelAdmin):
    list_display = ("client_id", "role", "content", "created_at")
    search_fields = ("content", "client_id")


@admin.register(PersonalMemory)
class PersonalMemoryAdmin(admin.ModelAdmin):
    list_display = ("client_id", "memory_key", "memory_value", "updated_at")
    search_fields = ("memory_key", "memory_value", "client_id")