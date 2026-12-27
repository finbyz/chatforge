"""How many messages a visitor may send (chatforge.visitor)."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from chatforge import api, visitor


class MemoryCache:
    def __init__(self):
        self.values = {}

    def make_key(self, key):
        return key

    def set(self, key, value, ex=None, nx=None):
        self.values.setdefault(key, value)

    def incrby(self, key, by):
        self.values[key] += by
        return self.values[key]

    def end_hour(self):
        self.values = {k: v for k, v in self.values.items() if "_per_hour" not in k}


class TestMessageLimits(UnitTestCase):
    def setUp(self):
        self.cache = MemoryCache()
        for patcher in (
            patch.object(frappe, "cache", self.cache),
            patch.object(frappe.local, "request", SimpleNamespace(headers={}), create=True),
            patch.object(frappe.local, "request_ip", "", create=True),
            patch.dict(frappe.local.conf, dict.fromkeys(visitor.LIMITS)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _send(self, address="198.51.100.1", times=1):
        frappe.local.request_ip = address
        return [visitor.over_message_limit("BOT") for _ in range(times)]

    def test_ten_an_hour(self):
        self.assertEqual(self._send(times=11), [None] * 10 + ["chatforge_messages_per_hour"])
        self.assertEqual(self._send("198.51.100.2"), [None])

    def test_fifty_a_day(self):
        for _ in range(5):
            self.assertEqual(self._send(times=10), [None] * 10)
            self.cache.end_hour()
        self.assertEqual(self._send(), ["chatforge_messages_per_day"])

    def test_the_bot_has_a_total(self):
        for i in range(10):
            self._send(f"198.51.100.{i}", 10)
        self.assertEqual(self._send("203.0.113.1"), ["chatforge_bot_messages_per_hour"])

    def test_changing_ipv6_address_does_not_help(self):
        sent = [self._send(f"2001:db8:1:2::{i:x}")[0] for i in range(1, 12)]
        self.assertEqual(sent[-1], "chatforge_messages_per_hour")
        self.assertEqual(self._send("2001:db8:1:3::1"), [None])

    def test_site_config_changes_a_limit(self):
        frappe.local.conf["chatforge_messages_per_hour"] = 2
        self.assertEqual(self._send(times=3)[-1], "chatforge_messages_per_hour")

    def test_every_limit_has_a_reply(self):
        self.assertEqual(set(api.LIMIT_REACHED), set(visitor.LIMITS))
