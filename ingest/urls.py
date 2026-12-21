from django.urls import path

from . import capture, views

urlpatterns = [
    path("", views.paste_new, name="paste_new"),
    path("senden/", views.bookmarklet, name="bookmarklet"),
    path("erfassen/", capture.capture, name="capture"),
    path("iudb.user.js", capture.userscript, name="userscript"),
    path("verlauf/", views.paste_list, name="paste_list"),
    path("<int:pk>/", views.paste_detail, name="paste_detail"),
    path("<int:pk>/neu-auswerten/", views.paste_reparse, name="paste_reparse"),
    path("<int:pk>/loeschen/", views.paste_delete, name="paste_delete"),
]
