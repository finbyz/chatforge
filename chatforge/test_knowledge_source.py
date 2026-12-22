"""The chatbot's knowledge source switch (site config chatforge_knowledge_source)."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from chatforge import api


def _agent(kb="website_knowledge_base"):
    return frappe._dict(knowledge_base=kb)


class TestKnowledgeSource(UnitTestCase):
    def tearDown(self):
        frappe.local.conf.pop("chatforge_knowledge_source", None)
        frappe.local.conf.pop("chatforge_flow_knowledge_base", None)

    def _store(self):
        store = MagicMock()
        store.search.return_value = [{"content": "Old base text", "metadata": {"url": "https://example.com/old"}}]
        return store

    def test_default_reads_the_agent_knowledge_base(self):
        store = self._store()
        with patch.object(frappe, "get_doc", return_value=MagicMock(get_vector_store=lambda: store)):
            note = api._kb_context(_agent(), "What do you offer manufacturers?", [])
        self.assertIn("Source: https://example.com/old", note)
        store.search.assert_called_once()

    def test_flow_reads_the_flow_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        frappe.local.conf.chatforge_flow_knowledge_base = "Website"
        hits = [{"text": "Flow text", "url": "https://example.com/new"}]
        with patch("finbyzai.hub.flow_bridge.knowledge_search", return_value=hits) as search:
            note = api._kb_context(_agent(), "What do you offer manufacturers?", [])
        self.assertIn("Source: https://example.com/new\nFlow text", note)
        self.assertEqual(search.call_args.args[0], ["Website"])

    def test_flow_works_without_an_agent_knowledge_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        frappe.local.conf.chatforge_flow_knowledge_base = "Website"
        with patch("finbyzai.hub.flow_bridge.knowledge_search", return_value=[]):
            note = api._kb_context(_agent(kb=None), "What do you offer manufacturers?", [])
        self.assertIn("No matching Knowledge Base content", note)

    def test_flow_failure_falls_back_to_the_agent_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        frappe.local.conf.chatforge_flow_knowledge_base = "Website"
        store = self._store()
        with patch("finbyzai.hub.flow_bridge.knowledge_search", side_effect=RuntimeError("down")), \
                patch.object(frappe, "log_error") as log, \
                patch.object(frappe, "get_doc", return_value=MagicMock(get_vector_store=lambda: store)):
            note = api._kb_context(_agent(), "What do you offer manufacturers?", [])
        self.assertIn("https://example.com/old", note)
        log.assert_called_once()

    def test_flow_without_a_base_name_reads_the_agent_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        store = self._store()
        with patch("finbyzai.hub.flow_bridge.knowledge_search") as search, \
                patch.object(frappe, "get_doc", return_value=MagicMock(get_vector_store=lambda: store)):
            api._kb_context(_agent(), "What does the company do?", [])
        search.assert_not_called()
        store.search.assert_called_once()

    def test_no_base_anywhere_gives_no_note(self):
        self.assertIsNone(api._kb_context(_agent(kb=None), "What do you do?", []))

    def test_studio_is_told_which_base_each_chatbot_reads(self):
        bot = frappe._dict(name="CBS-1", bot_name="Bot", enabled=1, ai_agent="Old Agent")
        with patch.object(frappe, "get_all", return_value=[bot]):
            with patch.object(api, "_use_flow", return_value=True), patch.object(api, "_flow_knowledge_base", return_value="Base"):
                self.assertEqual(api.knowledge_users()[0]["knowledge_base"], "Base")
            with patch.object(api, "_use_flow", return_value=False):
                self.assertIsNone(api.knowledge_users()[0]["knowledge_base"])
