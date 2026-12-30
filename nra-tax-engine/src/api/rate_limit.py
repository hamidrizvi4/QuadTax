"""Shared ``slowapi`` rate limiter: how much one visitor, and everyone together, may ask."""

from __future__ import annotations

import ipaddress
import os

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

# How many proxies of ours add an address to X-Forwarded-For. The visitor can write
# anything in front of those, so the list is counted from its end.
_PROXIES_ENV = "QUADTAX_TRUSTED_PROXIES"


def client_key(request: Request) -> str:
    """The visitor's address.

    All traffic arrives from our own Next.js server, so the socket address is the
    same for everyone and would make all users share one quota. That server passes
    the address it was given on; only requests with the valid API key get here.
    """
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if not hops:
        return get_remote_address(request)
    hop = hops[-min(int(os.getenv(_PROXIES_ENV, "1")), len(hops))]
    try:
        address = ipaddress.ip_address(hop)
    except ValueError:
        return hop
    if address.version == 4:
        return hop
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    # One household gets a whole /64 of IPv6 addresses.
    return str(ipaddress.ip_network((address, 64), strict=False))


# Counters live in each worker process. Point this at Redis ("redis://...") when
# running several workers or machines, so they count together.
limiter = Limiter(
    key_func=client_key,
    storage_uri=os.getenv("QUADTAX_RATE_LIMIT_STORAGE", "memory://"),
)

# POST /ocr asks the model once or twice per file, one file per request. The second
# limit holds however many addresses the uploads come from.
# POST /submit renders PDFs. Healthz is deliberately not limited.
OCR_RATE_LIMIT = "60/minute"
OCR_TOTAL_LIMIT = "600/minute"
SUBMIT_RATE_LIMIT = "20/minute"
# Making a passkey takes two requests, and so does each sign-in.
NEW_ACCOUNT_LIMIT = "60/hour"  # a campus can share one address
SIGN_IN_LIMIT = "30/minute"
