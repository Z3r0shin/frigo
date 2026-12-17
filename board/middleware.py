from django.contrib.auth.views import redirect_to_login

# Paths that load without signing in. Entries ending in "/" are prefixes, the others are exact.
# The passkey package's passwordless-login endpoints are named one by one (never the whole /webauthn/ prefix);
# its registration endpoints stay behind sign-in. jsi18n holds the login page's button texts.
ALLOWED_ANONYMOUS_PATHS = (
    "/connexion/",
    "/static/",
    "/manifest.webmanifest",
    "/sw.js",
    "/webauthn/authentication/begin/",
    "/webauthn/authentication/complete/",
    "/webauthn/jsi18n/",
)


def is_allowed_anonymous(path):
    for allowed in ALLOWED_ANONYMOUS_PATHS:
        if allowed.endswith("/"):
            if path.startswith(allowed):
                return True
        elif path == allowed:
            return True
    return False


class LoginRequiredEverywhere:
    """Redirect anonymous visitors to the login page, except on the allowed paths.

    /api/ is left to DRF, which answers 401 itself.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if (
            not request.user.is_authenticated
            and not path.startswith("/api/")
            and not is_allowed_anonymous(path)
        ):
            return redirect_to_login(request.get_full_path())
        return self.get_response(request)
