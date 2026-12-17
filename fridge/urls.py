from django.contrib import admin
from django.urls import include, path

from board import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("connexion/", views.FamilyLoginView.as_view(), name="login"),
    path("deconnexion/", views.FamilyLogoutView.as_view(), name="logout"),
    path("compte/", views.account_page, name="account"),
    path("compte/appareil/<int:pk>/retirer/", views.remove_passkey, name="remove-passkey"),
    path("webauthn/", include("django_otp_webauthn.urls", namespace="otp_webauthn")),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service-worker"),
]
