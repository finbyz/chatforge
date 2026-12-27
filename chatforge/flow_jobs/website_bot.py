"""The website chatbot's reply, written by one direct model call that is streamed.

Flow can chat with guests, but it streams to browsers through socket.io only, starts a
session in about 4 seconds and searches the knowledge base as a tool (two more model calls
before the first word). So the bot keeps its own streaming endpoint and calls the model
itself. Nothing here reads the AI Agent doctype:

- prompt: the System Prompt of the bot's Chatbot Settings
- model: site config `chatforge_flow_model`, else DEFAULT_MODEL, with the key of its Flow Model
- facts: the Flow knowledge base named in site config `chatforge_flow_knowledge_base`,
  searched before the model is called
- leads: the checked writers in chatforge.chatbot.leads, with the caps of flow_tools
- cost: every model call is one AI Call row (finbyzai.hub.ledger), linked to the Conversation

Switched on by site config `chatforge_reply_engine` = "direct". chatforge.api falls back to
the AI Agent path when this one fails before its first word.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import frappe

from chatforge.chatbot import flow_tools, leads

ENGINE = "chatforge"
AGENT = "chatforge/website_bot"  # the label of these calls in the AI Call ledger
DEFAULT_MODEL = "anthropic/claude-haiku-5-5"
MAX_TOKENS = 1500
TIMEOUT = 60
KB_RESULTS = 5
KB_RESULT_CHARS = 1500
MAX_TOOL_ROUNDS = 4
STOPPED = "I'm having trouble with the AI service. Please try again later."

KB_NOTE = (
	"KNOWLEDGE BASE RESULTS for the visitor's latest message. The search has already been run "
	"for you (you have no search tool). Use these for facts, and share only links listed here, as "
	"markdown links with a descriptive name. Never cite or number these results in your reply "
	"(no [1], [2], source lists or footnotes)."
)

CRM_LEAD_TOOL = {
	"type": "function",
	"function": {
		"name": "create_crm_lead",
		"description": (
			"Create a CRM Lead (source Chatbot) from this chat, once you have the visitor's name and "
			"email. If a Lead already has that email or phone, the note is added to it instead of "
			"making a duplicate. The sales team is notified. Show the visitor the returned message."
		),
		"parameters": {
			"type": "object",
			"properties": {
				"full_name": {"type": "string", "description": "Visitor's full name"},
				"email": {"type": "string", "description": "Visitor's email address"},
				"company_name": {"type": "string", "description": "Organization the visitor works for"},
				"phone": {"type": "string", "description": "Phone or mobile number, as the visitor gave it"},
				"summary": {
					"type": "string",
					"description": (
						"One or two sentences on what the visitor asked for, in their terms. Do not "
						"invent a requirement. Leave empty if they stated none."
					),
				},
			},
			"required": ["full_name", "email"],
		},
	},
}

CHATBOT_LEAD_TOOL = {
	"type": "function",
	"function": {
		"name": "create_chatbot_lead",
		"description": (
			"Save the visitor as a Chatbot Lead, once you have their name and email. Show the "
			"visitor the returned message."
		),
		"parameters": {
			"type": "object",
			"properties": {
				"full_name": {"type": "string", "description": "Visitor's full name"},
				"email": {"type": "string", "description": "Visitor's email address"},
				"company_name": {"type": "string", "description": "Visitor's company"},
			},
			"required": ["full_name", "email"],
		},
	},
}


class NotReady(Exception):
	"""The direct reply is not set up on this site, so the caller uses the AI Agent path."""


def enabled() -> bool:
	return (frappe.conf.get("chatforge_reply_engine") or "").strip().lower() == "direct"


def model_name() -> str:
	return (frappe.conf.get("chatforge_flow_model") or DEFAULT_MODEL).strip()


def knowledge_base() -> str | None:
	return (frappe.conf.get("chatforge_flow_knowledge_base") or "").strip() or None


def lead_tool() -> dict:
	"""The one lead tool the model gets: site config `chatforge_lead_tool` ("crm" or "chatbot"),
	else the CRM Lead where ERPNext's Lead exists."""
	choice = (frappe.conf.get("chatforge_lead_tool") or "").strip().lower()
	if choice not in ("crm", "chatbot"):
		choice = "crm" if frappe.db.exists("DocType", "Lead") else "chatbot"
	return CRM_LEAD_TOOL if choice == "crm" else CHATBOT_LEAD_TOOL


def stream_reply(config, query, conversation=None, chat_history=None):
	"""Yield the reply to `query` as the model writes it.

	Raises NotReady before any model call when the prompt or the knowledge base is missing.
	A used-up hub budget gives the visitor the usual "try later" line, with no fallback."""
	from finbyzai.hub import flow_bridge, ledger

	prompt = (config.get("system_prompt") or "").strip()
	if not prompt:
		raise NotReady(f"Chatbot Settings {config.name} has no System Prompt")
	kb = knowledge_base()
	if not kb:
		raise NotReady("site config chatforge_flow_knowledge_base is not set")
	try:
		ledger.check_budget(engine=ENGINE, user=frappe.session.user)
	except ledger.BudgetExceeded:
		frappe.log_error(title="Chatbot stopped by an AI budget", message=frappe.get_traceback())
		yield STOPPED
		return

	kwargs = flow_bridge.litellm_kwargs(model_name())
	messages = [
		{"role": "system", "content": prompt},
		{"role": "system", "content": kb_note(_passages(kb, search_text(query, chat_history)))},
	]
	for turn in chat_history or []:
		content = (turn.get("content") or "").strip()
		if content:
			messages.append({"role": "user" if turn.get("role") == "user" else "assistant", "content": content})
	messages.append({"role": "user", "content": query})

	tools = [lead_tool()]
	for _ in range(MAX_TOOL_ROUNDS):
		message = yield from _model_call(kwargs, messages, tools, conversation)
		calls = message.get("tool_calls") or []
		if not calls:
			return
		messages.append(message)
		for call in calls:
			result = _run_tool(call, config, conversation)
			messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})


def search_text(query, chat_history) -> str:
	"""A short message ("tell me more", "price?") is searched with the previous question."""
	if len(query.split()) >= 6:
		return query
	previous = next((m.get("content") for m in reversed(chat_history or []) if m.get("role") == "user"), None)
	return f"{previous}\n{query}" if previous else query


def kb_note(passages) -> str:
	"""The search results as a note for the model. `passages` are (url, text) pairs."""
	lines = [KB_NOTE]
	for url, text in passages:
		text = (text or "").strip()[:KB_RESULT_CHARS]
		if text:
			lines.append(f"Source: {url}\n{text}" if url else text)
	if len(lines) == 1:
		lines.append("(No matching Knowledge Base content was found.)")
	return "\n\n".join(lines)


def _passages(kb, search) -> list[tuple[str, str]]:
	from finbyzai.hub import flow_bridge

	hits = flow_bridge.knowledge_search([kb], search, KB_RESULTS)
	return [(hit.get("url") or "", hit.get("text") or "") for hit in hits]


def _model_call(kwargs, messages, tools, conversation):
	"""One streamed model call: yields the text, returns the whole assistant message as a dict.
	Always writes its AI Call row, also when the call fails or the visitor leaves midway."""
	import litellm

	started = time.monotonic()
	chunks = []
	error = None
	try:
		stream = litellm.completion(
			**{"max_tokens": MAX_TOKENS, **kwargs},
			messages=messages,
			tools=tools,
			stream=True,
			stream_options={"include_usage": True},
			timeout=TIMEOUT,
		)
		for chunk in stream:
			chunks.append(chunk)
			text = _delta_text(chunk)
			if text:
				yield text
	except Exception as exc:
		error = exc
		raise
	finally:
		response = _build(chunks, messages)
		_log(kwargs["model"], response, started, error, conversation)
	if response is None:
		return {"role": "assistant", "content": ""}
	message = response.choices[0].message
	calls = [
		{
			"id": call.id,
			"type": "function",
			"function": {"name": call.function.name, "arguments": call.function.arguments or "{}"},
		}
		for call in (message.tool_calls or [])
	]
	reply = {"role": "assistant", "content": message.content or ""}
	if calls:
		reply["tool_calls"] = calls
	return reply


def _delta_text(chunk) -> str:
	choices = getattr(chunk, "choices", None) or []
	delta = getattr(choices[0], "delta", None) if choices else None
	text = getattr(delta, "content", None)
	return text if isinstance(text, str) else ""


def _build(chunks, messages):
	"""The streamed chunks as one response (text, tool calls, usage), or None without chunks."""
	if not chunks:
		return None
	import litellm

	try:
		return litellm.stream_chunk_builder(chunks, messages=messages)
	except Exception:
		frappe.log_error(title="Chatbot reply could not be rebuilt", message=frappe.get_traceback())
		return None


def _log(model, response, started, error, conversation) -> None:
	"""One AI Call for this model call. A logging failure never reaches the visitor."""
	try:
		from finbyzai.hub import ledger

		ledger.log_call(
			source="Other",
			model=model,
			**usage_of(response),
			latency_ms=int((time.monotonic() - started) * 1000),
			status="Failed" if error else "Success",
			error=str(error) if error else None,
			engine=ENGINE,
			agent=AGENT,
			purpose="main",
			reference_doctype="Conversation" if conversation else None,
			reference_name=conversation,
		)
	except Exception:
		frappe.log_error(title="Chatbot AI Call not logged", message=frappe.get_traceback())


def usage_of(response) -> dict:
	"""Token counts and cost in the ledger's names. LiteLLM counts cached and cache-written
	tokens inside prompt_tokens, so they are taken out of the input count."""
	usage = getattr(response, "usage", None)
	if not usage:
		return {}
	details = getattr(usage, "prompt_tokens_details", None)
	cached = getattr(details, "cached_tokens", 0) or 0
	cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
	prompt = getattr(usage, "prompt_tokens", 0) or 0
	return {
		"input_tokens": max(prompt - cached - cache_write, 0),
		"output_tokens": getattr(usage, "completion_tokens", 0) or 0,
		"cache_read_tokens": cached,
		"cache_write_tokens": cache_write,
		"cost": _cost(response),
	}


def _cost(response) -> float | None:
	"""The provider-side cost LiteLLM works out; None lets the ledger use its own price table."""
	import litellm

	try:
		return litellm.completion_cost(completion_response=response) or None
	except Exception:
		return None


def _run_tool(call, config, conversation) -> dict:
	"""Run one lead tool call and return what the model should read."""
	name = call["function"]["name"]
	try:
		args = json.loads(call["function"]["arguments"] or "{}")
		if not isinstance(args, dict):
			raise ValueError("arguments are not an object")
		if name not in ("create_crm_lead", "create_chatbot_lead"):
			return {"success": False, "error": f"Unknown tool {name}"}
		# the same caps as the Flow tools: 3 leads a chat, and a daily total for the site
		ctx = SimpleNamespace(session_id=conversation or "no-conversation")
		if flow_tools._over_limit(ctx):
			return flow_tools._limited()
		text = lambda key: str(args.get(key) or "")  # noqa: E731
		if name == "create_crm_lead":
			result = leads.save_crm_lead(
				text("full_name"),
				text("email"),
				text("company_name"),
				text("phone"),
				text("summary"),
				conversation,
				fill_existing=False,
			)
		else:
			result = leads.save_chatbot_lead(
				text("full_name"), text("email"), text("company_name"), bot_settings=config.name, conversation=conversation
			)
		if result.get("success"):
			flow_tools._count(ctx)
			frappe.db.commit()  # the lead is kept even if the rest of the reply fails
		return result
	except Exception:
		frappe.log_error(title=f"Chatbot tool {name} failed", message=frappe.get_traceback())
		return {"success": False, "error": "Tool error: the action could not be completed"}


def copy_prompt_from_agent(settings_name: str) -> dict:
	"""One-time step before switching on: put the linked AI Agent's system message into the
	bot's System Prompt, which this module reads. Run by hand; the caller commits."""
	settings = frappe.get_doc("Chatbot Settings", settings_name)
	if not settings.ai_agent:
		return {"copied": False, "reason": "no AI Agent linked"}
	agent = frappe.get_doc("AI Agent", settings.ai_agent)
	parts = [
		(m.content or "").strip()
		for m in agent.messages or []
		if (m.get("type") or "system").lower() == "system" and (m.get("content_type") or "text") == "text"
	]
	prompt = "\n\n".join(p for p in parts if p)
	if not prompt:
		return {"copied": False, "reason": "the AI Agent has no system message"}
	old = settings.system_prompt or ""
	frappe.db.set_value("Chatbot Settings", settings_name, "system_prompt", prompt)
	return {"copied": True, "old_chars": len(old), "new_chars": len(prompt)}
