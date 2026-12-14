"""Lead tools for Flow agents (FinByzAI hub, TASK41809).

Public chatbot agents run these as Guest. They write only checked fields through
chatforge.chatbot.leads, and a session may save at most MAX_PER_SESSION leads, so a
visitor cannot turn the chat into a bulk-insert endpoint.
"""

from __future__ import annotations

from typing import Annotated

import frappe
from frappe.flow import tool
from frappe.utils import cint

from chatforge.chatbot import leads

MAX_PER_SESSION = 3
SESSION_TTL = 24 * 3600
# A visitor can open many chats, so the whole site also has a daily cap. Site config
# `chatforge_flow_leads_per_day` changes it.
DEFAULT_PER_DAY = 100


def _keys(ctx) -> tuple[str, str]:
	return (
		frappe.cache.make_key(f"chatforge_flow_leads:{ctx.session_id}"),
		frappe.cache.make_key(f"chatforge_flow_leads_day:{frappe.utils.today()}"),
	)


def _over_limit(ctx) -> bool:
	session_key, day_key = _keys(ctx)
	per_day = cint(frappe.conf.get("chatforge_flow_leads_per_day") or DEFAULT_PER_DAY)
	return cint(frappe.cache.get(session_key)) >= MAX_PER_SESSION or cint(frappe.cache.get(day_key)) >= per_day


def _count(ctx) -> None:
	"""Count a lead that was saved. Refused input does not use up the visitor's allowance."""
	for key, ttl in zip(_keys(ctx), (SESSION_TTL, 2 * SESSION_TTL), strict=True):
		if frappe.cache.incrby(key, 1) == 1:
			frappe.cache.expire(key, ttl)


def _limited():
	return {
		"success": False,
		"error": "Too many leads in this chat",
		"message": "I've already passed your details to our team. They'll be in touch soon.",
	}


@tool
def create_crm_lead(
	full_name: Annotated[str, "Visitor's full name"],
	email: Annotated[str, "Visitor's email address"],
	company_name: Annotated[str, "Organization the visitor works for"] = "",
	phone: Annotated[str, "Phone or mobile number, as the visitor gave it"] = "",
	summary: Annotated[
		str,
		"One or two sentences on what the visitor asked for, in their terms. Do not invent a "
		"requirement. Leave empty if they stated none.",
	] = "",
	*,
	ctx,
) -> dict:
	"""Create a CRM Lead (source Chatbot) from this chat, once you have the visitor's name
	and email. If a Lead already has that email or phone, the note is added to it instead
	of making a duplicate. The sales team is notified. Show the visitor the returned message."""
	if _over_limit(ctx):
		return _limited()
	result = leads.save_crm_lead(
		full_name, email, company_name, phone, summary, trail=f"Flow session: {ctx.session_id}", fill_existing=False
	)
	if result.get("success"):
		_count(ctx)
	return result


@tool
def create_chatbot_lead(
	full_name: Annotated[str, "Visitor's full name"],
	email: Annotated[str, "Visitor's email address"],
	company_name: Annotated[str, "Visitor's company"] = "",
	*,
	ctx,
) -> dict:
	"""Save the visitor as a Chatbot Lead, once you have their name and email. Show the
	visitor the returned message."""
	if _over_limit(ctx):
		return _limited()
	result = leads.save_chatbot_lead(full_name, email, company_name)
	if result.get("success"):
		_count(ctx)
	return result
