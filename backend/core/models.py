from django.db import models


class ChatMemory(models.Model):
    client_id = models.CharField(max_length=100)
    conversation_id = models.CharField(max_length=100, default="default")
    role = models.CharField(max_length=20)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["client_id", "conversation_id", "created_at"]),
        ]

    def __str__(self):
        return f"{self.role}: {self.content[:50]}"


class PersonalMemory(models.Model):
    CATEGORY_CHOICES = [
        ("personal", "Personal"),
        ("education", "Education"),
        ("career", "Career"),
        ("skills", "Skills"),
        ("preferences", "Preferences"),
        ("projects", "Projects"),
        ("goals", "Goals"),
        ("general", "General"),
    ]

    client_id = models.CharField(max_length=100)
    memory_key = models.CharField(max_length=100)
    memory_value = models.TextField()
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default="general")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("client_id", "memory_key")
        ordering = ["category", "memory_key"]
        indexes = [
            models.Index(fields=["client_id", "category"]),
        ]

    def __str__(self):
        return f"{self.memory_key}: {self.memory_value}"


class LibraryFile(models.Model):
    client_id = models.CharField(max_length=100, db_index=True)
    conversation_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    file = models.FileField(upload_to="arif_library/%Y/%m/")
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120, blank=True)
    size_bytes = models.PositiveBigIntegerField(default=0)
    generated_prompt = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.original_name


class PluginSetting(models.Model):
    client_id = models.CharField(max_length=100)
    plugin_key = models.CharField(max_length=60)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("client_id", "plugin_key")
        ordering = ["plugin_key"]

    def __str__(self):
        return f"{self.plugin_key}: {'enabled' if self.enabled else 'disabled'}"


class ChatConversation(models.Model):
    client_id = models.CharField(max_length=100)
    conversation_id = models.CharField(max_length=100)
    title = models.CharField(max_length=255, blank=True, default="")
    is_pinned = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    pin_hash = models.CharField(max_length=255, blank=True, default="")
    is_home = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("client_id", "conversation_id")
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["client_id", "is_archived"]),
            models.Index(fields=["client_id", "is_pinned"]),
        ]

    def __str__(self):
        return self.title or self.conversation_id
