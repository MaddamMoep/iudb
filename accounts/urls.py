from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("anmelden/", auth_views.LoginView.as_view(template_name="accounts/login.html"), name="login"),
    path("abmelden/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "passwort/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/password_change.html", success_url="/konto/profil/"
        ),
        name="password_change",
    ),
    path("profil/", views.profile, name="profile"),
    path("profil/schluessel/", views.token_create, name="token_create"),
    path("profil/schluessel/<int:pk>/widerrufen/", views.token_revoke, name="token_revoke"),
    path("einladung/<str:token>/", views.register, name="register"),
    path("passwort-neu/<str:token>/", views.password_reset, name="password_reset"),
    path("mitglieder/", views.member_list, name="member_list"),
    path("mitglieder/<int:pk>/", views.member_edit, name="member_edit"),
    path("mitglieder/<int:pk>/handeln/", views.acting_start, name="acting_start"),
    path("mitglieder/<int:pk>/passwort-link/", views.password_reset_create, name="password_reset_create"),
    path("mitglieder/handeln-beenden/", views.acting_stop, name="acting_stop"),
    path("mitglieder/abwesenheiten/", views.absence_list, name="absence_list"),
    path("mitglieder/abwesenheiten/<int:pk>/loeschen/", views.absence_delete, name="absence_delete"),
    path("einladungen/", views.invite_list, name="invite_list"),
    path("einladungen/<int:pk>/widerrufen/", views.invite_revoke, name="invite_revoke"),
    path("protokoll/", views.audit_log, name="audit_log"),
]
