from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from chatforge.chatbot import flow_agents, flow_tools


class TestFlowAgents(IntegrationTestCase):
	def tearDown(self):
		frappe.local.conf.pop("chatforge_flow_knowledge_base", None)

	def _declare(self, instructions="Answer from the knowledge base."):
		with patch.object(flow_agents, "Knowledge", lambda title: SimpleNamespace(name=title)), patch.object(
			flow_agents, "_instructions", return_value=instructions
		):
			return flow_agents.agents()

	def test_website_bot_is_public_and_uses_the_lead_tool_and_the_configured_kb(self):
		frappe.local.conf.chatforge_flow_knowledge_base = "Website"
		(agent,) = self._declare()
		self.assertEqual(agent.name, "chatforge/website_bot")
		self.assertTrue(agent.public)
		self.assertEqual([t.name for t in agent.tools], [flow_tools.create_crm_lead.name])
		self.assertEqual(agent.knowledge[0].name, "Website")

	def test_not_declared_without_a_knowledge_base_name(self):
		self.assertEqual(self._declare(), [])

	def test_not_declared_without_instructions(self):
		frappe.local.conf.chatforge_flow_knowledge_base = "Website"
		self.assertEqual(self._declare(instructions=None), [])

	def test_not_declared_when_the_knowledge_base_cannot_be_made(self):
		frappe.local.conf.chatforge_flow_knowledge_base = "Website"

		def refuse(title):
			frappe.throw("Set an embedding model in Flow Knowledge Settings")

		with patch.object(flow_agents, "Knowledge", refuse), patch.object(
			flow_agents, "_instructions", return_value="x"
		), patch.object(frappe, "log_error"):
			self.assertEqual(flow_agents.agents(), [])
