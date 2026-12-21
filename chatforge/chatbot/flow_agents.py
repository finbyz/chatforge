"""Flow agents declared by chatforge (FinByzAI hub).

The website bot: a public Flow agent that answers from a Flow knowledge base and saves
leads with the narrow lead tool. Nothing about it is fixed in code, so each site sets its own:

- site config `chatforge_flow_knowledge_base`: the Flow knowledge base to answer from.
  Without it the agent is not declared.
- instructions: the System Prompt of the first enabled Chatbot Settings, or else the system
  message of its linked AI Agent. Without either the agent is not declared.
- site config `chatforge_flow_model` (optional): the model, default below.
"""

from __future__ import annotations

import frappe
from frappe.flow import Agent
from frappe.flow.knowledge import Knowledge

from chatforge.chatbot.flow_tools import create_crm_lead

AGENT_NAME = "website_bot"
DEFAULT_MODEL = "anthropic/claude-haiku-5-5"


def _knowledge_base_name() -> str | None:
	return (frappe.conf.get("chatforge_flow_knowledge_base") or "").strip() or None


def _instructions() -> str | None:
	"""The site's own bot instructions, from its first enabled Chatbot Settings."""
	settings = frappe.get_all(
		"Chatbot Settings",
		filters={"enabled": 1},
		fields=["system_prompt", "ai_agent"],
		order_by="creation asc",
		limit=1,
	)
	if not settings:
		return None
	prompt = (settings[0].system_prompt or "").strip()
	if prompt:
		return prompt
	if settings[0].ai_agent:
		agent = frappe.get_doc("AI Agent", settings[0].ai_agent)
		parts = [
			(m.content or "").strip()
			for m in agent.messages or []
			if (m.get("type") or "system").lower() == "system" and (m.get("content_type") or "text") == "text"
		]
		return "\n\n".join(p for p in parts if p) or None
	return None


def agents() -> list[Agent]:
	kb_name = _knowledge_base_name()
	if not kb_name:
		return []
	instructions = _instructions()
	if not instructions:
		return []
	# Flow refuses to make a knowledge base until an embedding model is set. Without the
	# knowledge base this public bot would answer from memory, so it is not declared.
	try:
		knowledge = Knowledge(kb_name)
	except frappe.ValidationError:
		frappe.log_error(title=f"chatforge/{AGENT_NAME} not declared", message=frappe.get_traceback())
		return []
	return [
		Agent(
			name=AGENT_NAME,
			model=(frappe.conf.get("chatforge_flow_model") or DEFAULT_MODEL),
			description="Website chatbot: answers from the site's knowledge base and saves leads.",
			instructions=instructions,
			tools=[create_crm_lead],
			knowledge=knowledge,
			max_iterations=12,
			public=True,
		)
	]
