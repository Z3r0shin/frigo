import ipaddress


def client_address(request):
    """The visitor's address for the sign-in lockout.

    Tailscale's serve proxy SETS X-Forwarded-For to the connecting client's address, Funnel visitors included, and
    replaces whatever the client sent (tailscale v1.102.5, ipn/ipnlocal/serve.go, addProxyForwardedHeaders). Only
    that proxy reaches gunicorn, so the header is trusted when it holds exactly one valid address.

    An IPv6 address counts as its whole /64: one home or phone line owns a /64, so changing address inside it must not
    reset the count.
    """
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").strip()
    try:
        address = ipaddress.ip_address(forwarded)
    except ValueError:
        return request.META.get("REMOTE_ADDR")
    if address.version == 6 and address.ipv4_mapped is None:
        return str(ipaddress.ip_network(f"{address}/64", strict=False).network_address)
    if address.version == 6:
        return str(address.ipv4_mapped)
    return str(address)
