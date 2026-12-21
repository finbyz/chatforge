"""The chatbot's knowledge source switch (site config chatforge_knowledge_source)."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from chatforge import api


def _agent(kb="finbyz_tech_knowledge_base"):
    return frappe._dict(knowledge_base=kb)


class TestKnowledgeSource(UnitTestCase):
    def tearDown(self):
        frappe.local.conf.pop("chatforge_knowledge_source", None)

    def _store(self):
        store = MagicMock()
        store.search.return_value = [{"content": "Old base text", "metadata": {"url": "https://finbyz.tech/old"}}]
        return store

    def test_default_reads_the_agent_knowledge_base(self):
        store = self._store()
        with patch.object(frappe, "get_doc", return_value=MagicMock(get_vector_store=lambda: store)):
            note = api._kb_context(_agent(), "What does Finbyz Tech do for manufacturers?", [])
        self.assertIn("Source: https://finbyz.tech/old", note)
        store.search.assert_called_once()

    def test_flow_reads_the_flow_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        hits = [{"text": "Flow text", "url": "https://finbyz.tech/new"}]
        with patch("finbyzai.hub.flow_bridge.knowledge_search", return_value=hits) as search:
            note = api._kb_context(_agent(), "What does Finbyz Tech do for manufacturers?", [])
        self.assertIn("Source: https://finbyz.tech/new\nFlow text", note)
        self.assertEqual(search.call_args.args[0], [api.FLOW_KNOWLEDGE_BASE])

    def test_flow_works_without_an_agent_knowledge_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        with patch("finbyzai.hub.flow_bridge.knowledge_search", return_value=[]):
            note = api._kb_context(_agent(kb=None), "What does Finbyz Tech do for manufacturers?", [])
        self.assertIn("No matching Knowledge Base content", note)

    def test_flow_failure_falls_back_to_the_agent_base(self):
        frappe.local.conf.chatforge_knowledge_source = "flow"
        store = self._store()
        with patch("finbyzai.hub.flow_bridge.knowledge_search", side_effect=RuntimeError("down")), \
                patch.object(frappe, "log_error") as log, \
                patch.object(frappe, "get_doc", return_value=MagicMock(get_vector_store=lambda: store)):
            note = api._kb_context(_agent(), "What does Finbyz Tech do for manufacturers?", [])
        self.assertIn("https://finbyz.tech/old", note)
        log.assert_called_once()

    def test_no_base_anywhere_gives_no_note(self):
        self.assertIsNone(api._kb_context(_agent(kb=None), "What does Finbyz Tech do?", []))
