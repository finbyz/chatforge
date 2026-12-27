# AI Tool: Create CRM Lead
# Module: Chatbot
#
# The LangChain tool for older FinByzAI agents. The logic is in chatforge.chatbot.leads,
# shared with the Flow tool chatforge.chatbot.flow_tools.create_crm_lead.
#
# Link it by creating an AI Tool named exactly "Create CRM Lead" with module Chatbot and
# From Package blank. AI Tool.get_tool_path() derives the dotted path from the module and
# the record name, so both the record name and this filename have to stay as they are.

import json
from types import SimpleNamespace

import frappe
from langchain.tools import tool

from chatforge.chatbot import flow_tools, leads

# kept for code that imported them from here
LEAD_SOURCE = leads.LEAD_SOURCE
lead_source_field = leads.lead_source_field
ensure_lead_source = leads.ensure_lead_source


@tool("create_crm_lead", return_direct=False)
def create_crm_lead_tool(
    full_name: str,
    email: str,
    company_name: str = "",
    phone: str = "",
    summary: str = "",
) -> str:
    """
    Create a CRM Lead from this chatbot conversation.

    Call this only once you have the visitor's name and email. It creates a Lead
    with source "Chatbot" and stores a short note of what the visitor is after, so
    the sales team can follow up without reading the chat. If a Lead already exists
    for that email or phone, the note is added to it instead of creating a duplicate.

    Args:
        full_name: Full name of the visitor (required)
        email: Email address of the visitor (required, must be a valid address)
        company_name: Organization the visitor works for (optional)
        phone: Phone or mobile number (optional)
        summary: One or two sentences on what the visitor actually asked for, in
            their terms. Summarise only what they typed. Leave empty if they stated
            no requirement.

    Returns:
        JSON string with the outcome and a message to show the visitor.
    """
    try:
        conversation = getattr(frappe.local, "chatbot_conversation", None)
        # in a public chat: the same caps as the other lead tools, and no edits to an existing Lead
        in_chat = bool(getattr(frappe.local, "chatbot_bot_settings", None))
        ctx = SimpleNamespace(session_id=conversation or "no-conversation")
        if in_chat and flow_tools._over_limit(ctx):
            return json.dumps(flow_tools._limited())
        result = leads.save_crm_lead(
            full_name, email, company_name, phone, summary, conversation, fill_existing=not in_chat
        )
        if result.get("success"):
            if in_chat:
                flow_tools._count(ctx)
            frappe.db.commit()
        return json.dumps(leads.for_model(result) if in_chat else result)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Chatbot - Create CRM Lead Tool")
        return json.dumps({
            "success": False,
            "error": "The lead could not be saved",
            "message": "I hit a problem saving your details. Please try again, or email us directly.",
        })
