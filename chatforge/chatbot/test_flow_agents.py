from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from chatforge.chatbot import flow_agents, flow_tools


class TestFlowAgents(IntegrationTestCase):
	def test_finbyz_bot_is_public_and_uses_the_lead_tool_and_website_kb(self):
		with patch.object(flow_agents, "Knowledge", lambda title: SimpleNamespace(name=title)):
			(agent,) = flow_agents.agents()
		self.assertEqual(agent.name, "chatforge/finbyz_bot")
		self.assertTrue(agent.public)
		self.assertEqual([t.name for t in agent.tools], [flow_tools.create_crm_lead.name])
		self.assertEqual(agent.knowledge[0].name, flow_agents.WEBSITE_KB)

	def test_job_seekers_are_never_asked_for_details(self):
		text = flow_agents.FINBYZ_BOT_INSTRUCTIONS
		self.assertIn("JOB SEEKERS", text)
		self.assertIn("/careers/job-openings", text)

	def test_not_declared_when_the_knowledge_base_cannot_be_made(self):
		def refuse(title):
			frappe.throw("Set an embedding model in Flow Knowledge Settings")

		with patch.object(flow_agents, "Knowledge", refuse), patch.object(frappe, "log_error"):
			self.assertEqual(flow_agents.agents(), [])
