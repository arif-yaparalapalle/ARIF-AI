from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("health/", views.health_check, name="health_check"),
    path("chat/", views.chat_view, name="chat"),
    path("chat-history/", views.chat_history_view, name="chat_history"),
    path("conversations/", views.conversations_view, name="conversations"),
    path("conversations/action/", views.conversation_action_view, name="conversation_action"),
    path("conversations/unlock/", views.conversation_unlock_view, name="conversation_unlock"),

    # PERSONAL MEMORY APIs
    path("memories/", views.memory_list_view, name="memory_list"),
    path("memories/update/", views.memory_update_view, name="memory_update"),
    path("memories/delete/", views.memory_delete_view, name="memory_delete"),

    # LIBRARY APIs
    path("library/", views.library_list_view, name="library_list"),
    path("library/upload/", views.library_upload_view, name="library_upload"),
    path("library/<int:file_id>/download/", views.library_download_view, name="library_download"),
    path("library/<int:file_id>/read/", views.library_read_view, name="library_read"),
    path("library/<int:file_id>/delete/", views.library_delete_view, name="library_delete"),

    # IMAGE STUDIO AND PLUGINS
    path("images/generate/", views.image_generate_view, name="image_generate"),
    path("plugins/", views.plugins_view, name="plugins"),
    path("plugins/toggle/", views.plugin_toggle_view, name="plugin_toggle"),
]
