# LangChain tool for: create_chatbot_lead
# Module: Chatbot
#
# The logic is in chatforge.chatbot.leads, shared with the Flow tool
# chatforge.chatbot.flow_tools.create_chatbot_lead.

import json

import frappe
from langchain.tools import tool

from chatforge.chatbot import leads


@tool("create_chatbot_lead", return_direct=False)
def create_chatbot_lead_tool(full_name: str, email: str, company_name: str = "") -> str:
    """
    Create a new Chatbot Lead record from chatbot conversation.

    Call this ONLY when you have collected the user's full name and email.

    Args:
        full_name: Full name of the lead (required)
        email: Email address of the lead (required, must be valid format)
        company_name: Company name of the lead (optional)

    Returns:
        JSON string with success status and lead details
    """
    try:
        result = leads.save_chatbot_lead(
            full_name,
            email,
            company_name,
            bot_settings=getattr(frappe.local, "chatbot_bot_settings", None),
            conversation=getattr(frappe.local, "chatbot_conversation", None),
        )
        if result.get("success") and not result.get("existing"):
            frappe.db.commit()
        return json.dumps(result)
    except Exception as e:
        frappe.log_error(f"Create Chatbot Lead Error: {str(e)}", "Chatbot SaaS - Create Lead Tool")
        return json.dumps({
            "success": False,
            "error": str(e),
            "message": "I'm having trouble saving your information. Please try again or contact us directly.",
        })
