from django.contrib import admin
from django.urls import include, path

from board import views

urlpatterns = [
    path("", views.babillard, name="board"),
    path("notes/nouvelle/", views.note_new, name="note-new"),
    path("notes/<uuid:public_id>/", views.note_page, name="note"),
    path("notes/<uuid:public_id>/modifier/", views.note_edit, name="note-edit"),
    path("notes/<uuid:public_id>/retirer/", views.note_withdraw, name="note-withdraw"),
    path("notes/<uuid:public_id>/repondre/", views.note_answer, name="note-answer"),
    path("historique/", views.historique, name="history"),
    path("cloche/", views.bell, name="bell"),
    path("cloche/compte/", views.bell_count, name="bell-count"),
    path("cloche/<uuid:public_id>/", views.bell_open, name="bell-open"),
    path("reglages/", views.reglages, name="reglages"),
    path("reglages/categories/", views.category_add, name="category-add"),
    path("reglages/categories/<int:pk>/", views.category_edit, name="category-edit"),
    path("reglages/categories/<int:pk>/actif/", views.category_active, name="category-active"),
    path("reglages/couleurs/<int:pk>/", views.member_colors, name="member-colors"),
    path("reglages/jetons/<int:pk>/creer/", views.token_create, name="token-create"),
    path("reglages/jetons/<int:pk>/revoquer/", views.token_revoke, name="token-revoke"),
    path("reglages/debloquer/", views.unlock, name="unlock"),
    path("api/v1/", include("board.api.urls")),
    path("admin/", admin.site.urls),
    path("connexion/", views.FamilyLoginView.as_view(), name="login"),
    path("deconnexion/", views.FamilyLogoutView.as_view(), name="logout"),
    path("compte/", views.account_page, name="account"),
    path("compte/appareil/<int:pk>/retirer/", views.remove_passkey, name="remove-passkey"),
    path("webauthn/", include("django_otp_webauthn.urls", namespace="otp_webauthn")),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service-worker"),
    path("push/cle/", views.push_key, name="push-key"),
    path("push/abonner/", views.subscribe, name="push-subscribe"),
    path("push/verifier/", views.verify, name="push-verify"),
]
