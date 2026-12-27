"""The visitor's own address when the website passes chat requests on to this site.

Behind such a proxy every visitor has the proxy's address, so limits per address were shared by
all of them. The proxy sends the real address in X-Real-IP, but anyone who calls this site
directly can send that header too. So it is used only when the request comes from an address in
site config `chatforge_trusted_proxies` (a list). The proxy must set X-Real-IP itself.
"""

import ipaddress
from functools import wraps

import frappe
from frappe.utils import cint

HOUR = 60 * 60
# messages one visitor may send, and all visitors of one bot together. Site config changes them.
LIMITS = {
    "chatforge_messages_per_hour": 10,
    "chatforge_messages_per_day": 50,
    "chatforge_bot_messages_per_hour": 100,
}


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


def _network(address):
    """One home or phone gets a whole IPv6 /64 and can change address inside it: count it as one."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else address


def over_message_limit(bot):
    """Count one chat message. Returns the site config key of the limit it is over, else None."""
    if not getattr(frappe.local, "request", None):
        return None
    visitor = _network(frappe.local.request_ip)
    for name, who, seconds in (
        ("chatforge_messages_per_hour", visitor, HOUR),
        ("chatforge_messages_per_day", visitor, 24 * HOUR),
        ("chatforge_bot_messages_per_hour", "all", HOUR),
    ):
        key = frappe.cache.make_key(f"{name}:{bot}:{who}")
        frappe.cache.set(key, 0, ex=seconds, nx=True)
        if frappe.cache.incrby(key, 1) > (cint(frappe.conf.get(name)) or LIMITS[name]):
            return name
    return None
