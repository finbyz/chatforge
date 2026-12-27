"""The visitor's own address when the website passes chat requests on to this site.

Behind such a proxy every visitor has the proxy's address, so limits per address were shared by
all of them. The proxy sends the real address in X-Real-IP, but anyone who calls this site
directly can send that header too. So it is used only when the request comes from an address in
site config `chatforge_trusted_proxies` (a list). The proxy must set X-Real-IP itself.
"""

import ipaddress
from functools import wraps

import frappe


def visitor_address():
    """The address passed on by a trusted proxy, else None."""
    if frappe.local.request_ip not in (frappe.conf.get("chatforge_trusted_proxies") or []):
        return None
    try:
        return str(ipaddress.ip_address((frappe.get_request_header("X-Real-IP") or "").strip()))
    except ValueError:
        return None


def by_visitor(fn):
    """Use the visitor's address for this request. Put it above rate_limit."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if getattr(frappe.local, "request", None):
            frappe.local.request_ip = visitor_address() or frappe.local.request_ip
        return fn(*args, **kwargs)

    return wrapper
