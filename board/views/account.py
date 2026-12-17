from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.signals import user_logged_in
from django.contrib.auth.views import LoginView, LogoutView
from django.dispatch import receiver
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django_otp_webauthn.utils import get_credential_model

from board.models import PushSubscription

WebAuthnCredential = get_credential_model()


@receiver(user_logged_in)
def drop_foreign_push_subscription(sender, request, user, **kwargs):
    """A device that signs in stops receiving the previous account's pushes.

    The login pages post the device's push endpoint as `push_endpoint`. Passkey sign-in posts JSON without
    that field, so it is not covered here (push.js, Task 10, sends the endpoint another way).
    """
    endpoint = request.POST.get("push_endpoint", "") if request is not None else ""
    if endpoint:
        PushSubscription.objects.filter(endpoint=endpoint).exclude(account=user).delete()


class FamilyLoginView(LoginView):
    template_name = "board/connexion.html"
    redirect_authenticated_user = True


class FamilyLogoutView(LogoutView):
    """Sign out and forget this device's push subscription (POST only)."""

    def post(self, request, *args, **kwargs):
        endpoint = request.POST.get("push_endpoint", "")
        if endpoint and request.user.is_authenticated:
            PushSubscription.objects.filter(account=request.user, endpoint=endpoint).delete()
        return super().post(request, *args, **kwargs)


def account_page(request):
    if request.method == "POST":
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Mot de passe changé.")
            return redirect("account")
    else:
        form = PasswordChangeForm(request.user)
    return render(
        request,
        "board/mon_compte.html",
        {"form": form, "passkeys": WebAuthnCredential.objects.filter(user=request.user).order_by("created_at")},
    )


@require_POST
def remove_passkey(request, pk):
    credential = get_object_or_404(WebAuthnCredential, pk=pk, user=request.user)
    credential.delete()
    messages.success(request, "Appareil retiré.")
    return redirect("account")
