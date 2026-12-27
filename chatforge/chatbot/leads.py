"""Chatbot leads: the shared logic behind the lead tools.

Used by the Flow tools in chatforge.chatbot.flow_tools (FinByzAI hub, TASK41809) and by
the older LangChain tools in chatforge/chatbot/ai_tools, which only wrap these
functions. Nothing here commits; the caller does.

`save_crm_lead` writes the ERPNext Lead with source "Chatbot", or adds a note to the
Lead that already has the visitor's email or phone. `save_chatbot_lead` writes the
chat-side Chatbot Lead. Both are safe for guest chats: they write only the fields
listed here, after checking them.
"""

import json
import re

import frappe

LEAD_SOURCE = "Chatbot"

# A note, not a transcript. Long enough for a real requirement, short enough that
# a salesperson reads it before calling.
MAX_SUMMARY_CHARS = 1000

# Only the opening exchanges matter for the fallback; by message twelve the
# visitor is usually handing over their phone number.
MAX_FALLBACK_MESSAGES = 12

# The transcript Comment is the whole exchange, so it needs a far wider ceiling
# than the summary — but still a ceiling, since a Comment renders inline on the
# Lead and a runaway chat should not bury the rest of the timeline.
MAX_TRANSCRIPT_MESSAGES = 100
MAX_TRANSCRIPT_LINE_CHARS = 2000

EMAIL_PATTERN = re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$')


# ── conversation context ──────────────────────────────────────────────────────


def _conversation():
    """The Conversation this tool call belongs to.

    chatforge's call_ai_agent parks it on frappe.local for the duration of the
    request and deletes it afterwards, so it is only ever set while a tool is
    actually running inside a chat.
    """
    return getattr(frappe.local, "chatbot_conversation", None)


def _page_url(conversation):
    """The page the visitor was on when they opened the chat, if it was captured."""
    if not conversation:
        return ""
    raw = frappe.db.get_value("Conversation", conversation, "metadata")
    if not raw:
        return ""
    try:
        return (json.loads(raw) or {}).get("page_url") or ""
    except (TypeError, ValueError):
        return ""


def _transcript_rows(conversation, limit=None):
    """Every message in the chat, oldest first."""
    if not conversation:
        return []
    return frappe.get_all(
        "Conversation Message",
        filters={"parent": conversation, "parenttype": "Conversation"},
        fields=["sender", "content", "timestamp"],
        order_by="idx asc",
        limit=limit,
    )


def _transcript_html(conversation, page_url):
    """The whole conversation, both sides, as one Comment on the Lead.

    The Notes row carries the one-line summary a salesperson reads before
    calling; this is the full exchange for when they want the detail. It goes in
    a Comment rather than a second note so it stays out of the Notes list but
    is still on the Lead's own timeline, where the rest of the follow-up lands.
    """
    rows = _transcript_rows(conversation, limit=MAX_TRANSCRIPT_MESSAGES)
    if not rows:
        return ""

    lines = [f"<b>Chatbot conversation</b> — {frappe.utils.escape_html(conversation)}"]
    if page_url:
        lines.append(f"<small>Started on {frappe.utils.escape_html(page_url)}</small>")
    lines.append("<hr>")

    for row in rows:
        who = "Visitor" if (row.sender or "") == "User" else "Bot"
        text = " ".join((row.content or "").split())
        if not text:
            continue
        if len(text) > MAX_TRANSCRIPT_LINE_CHARS:
            text = text[:MAX_TRANSCRIPT_LINE_CHARS].rstrip() + "…"
        lines.append(f"<p><b>{who}:</b> {frappe.utils.escape_html(text)}</p>")

    if len(rows) == MAX_TRANSCRIPT_MESSAGES:
        lines.append(
            f"<p><small>Showing the first {MAX_TRANSCRIPT_MESSAGES} messages — "
            "open the Conversation for the rest.</small></p>"
        )

    return "".join(lines)


def _add_transcript_comment(lead, conversation, page_url):
    """Best-effort: the Lead is what matters, the transcript is a nicety."""
    if not conversation:
        return
    try:
        html = _transcript_html(conversation, page_url)
        if html:
            lead.add_comment("Comment", html)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Chatbot - Lead transcript comment")


def _visitor_summary(conversation):
    """What the visitor said, condensed — used when the agent passes no summary.

    Bot turns are dropped on purpose: they are the knowledge base talking, and
    repeating them back tells a salesperson nothing about the enquiry.
    """
    if not conversation:
        return ""

    rows = frappe.get_all(
        "Conversation Message",
        filters={"parent": conversation, "parenttype": "Conversation", "sender": "User"},
        fields=["content"],
        order_by="idx asc",
        limit=MAX_FALLBACK_MESSAGES,
    )

    said = [" ".join((row.content or "").split()) for row in rows]
    said = [line for line in said if line]
    if not said:
        return ""

    return ("Visitor asked: " + " | ".join(said))[:MAX_SUMMARY_CHARS].rstrip(" |")


def _note_html(summary, conversation, page_url):
    """The Notes row. Text Editor field, so this has to be HTML and escaped."""
    parts = [
        f"<p><b>Chatbot enquiry</b> — {frappe.utils.format_datetime(frappe.utils.now(), 'medium')}</p>",
        f"<p>{frappe.utils.escape_html(summary)}</p>",
    ]

    trail = []
    if conversation:
        trail.append(f"Conversation: {frappe.utils.escape_html(conversation)}")
    if page_url:
        trail.append(f"Page: {frappe.utils.escape_html(page_url)}")
    if trail:
        parts.append(f"<p><small>{' &middot; '.join(trail)}</small></p>")

    return "".join(parts)


def _append_note(doc, note):
    if not doc.meta.has_field("notes"):
        return False
    doc.append(
        "notes",
        {"note": note, "added_by": frappe.session.user, "added_on": frappe.utils.now_datetime()},
    )
    return True


def _close_conversation(conversation):
    """Mark the chat as converted.

    Best-effort: a failure here must not turn a captured lead into an error
    message for the visitor.
    """
    if not conversation:
        return
    try:
        frappe.db.set_value("Conversation", conversation, "status", "Lead Converted", update_modified=False)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Chatbot - Conversation status update")


# ── setup ─────────────────────────────────────────────────────────────────────


def lead_source_field():
    """Which field carries the enquiry's origin, and what it links to.

    ERPNext v15 had Lead.source → Lead Source. v16 dropped both and attributes
    leads through Lead.utm_source → UTM Source instead. The old `tabLead Source`
    table survives an upgrade as an orphan with no DocType behind it, so testing
    the field on Lead is the only reliable way to tell the two apart — checking
    the link doctype would quietly pick the dead one.

    Returns (fieldname, link_doctype, name_field) or (None, None, None) when
    neither exists.
    """
    meta = frappe.get_meta("Lead")
    if meta.has_field("utm_source"):
        return "utm_source", "UTM Source", "name"
    if meta.has_field("source"):
        return "source", "Lead Source", "source_name"
    return None, None, None


def ensure_lead_source():
    """The "Chatbot" source record, created on first use.

    Created here rather than left as a setup step, so a site that has not had the
    source added by hand still captures the enquiry instead of throwing a
    link-validation error at a visitor mid-conversation.
    """
    fieldname, link_doctype, name_field = lead_source_field()
    if not fieldname:
        return None, None

    if not frappe.db.exists(link_doctype, LEAD_SOURCE):
        doc = frappe.get_doc(
            {
                "doctype": link_doctype,
                name_field: LEAD_SOURCE,
                "description" if link_doctype == "UTM Source" else "details":
                    "Enquiries captured by the website chatbot.",
            }
        )
        # UTM Source is autoname: prompt, so the name has to be set explicitly.
        if link_doctype == "UTM Source":
            doc.name = LEAD_SOURCE
        doc.insert(ignore_permissions=True)

    return fieldname, LEAD_SOURCE


def _default_company():
    return (
        frappe.defaults.get_user_default("company")
        or frappe.db.get_single_value("Global Defaults", "default_company")
        or frappe.db.get_value("Company", {}, "name")
    )



# ── duplicates and notification ───────────────────────────────────────────────

PHONE_FIELDS = ("mobile_no", "phone", "whatsapp_no")
MAX_FIELD_CHARS = 140
NOTIFY_ROLE = "Sales Manager"  # site config chatforge_lead_notify_role replaces it
MAX_NOTIFY_USERS = 20


def find_existing_lead(email, phone):
    """The newest Lead with this email, else the one Lead with this phone number.

    A phone number shared by several Leads (a placeholder such as +919876543210 is on
    four Leads of the dev site) says nothing about who the visitor is, so it matches
    only when exactly one Lead has it, and only a Lead with no email: a Lead with another
    email is another person, and their record must not get this visitor's chat.
    """
    lead = frappe.db.get_value("Lead", {"email_id": email}, "name", order_by="creation desc")
    if lead or not phone:
        return lead
    meta = frappe.get_meta("Lead")
    matches = set()
    for field in PHONE_FIELDS:
        if meta.has_field(field):
            matches.update(frappe.get_all("Lead", filters={field: phone}, pluck="name", limit=2))
    if len(matches) != 1:
        return None
    lead = matches.pop()
    return None if frappe.db.get_value("Lead", lead, "email_id") else lead


def notify_sales(lead, existing):
    """A Notification Log for each enabled user with the notify role. Best-effort."""
    try:
        role = frappe.conf.get("chatforge_lead_notify_role") or NOTIFY_ROLE
        users = frappe.get_all(
            "Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent", distinct=True
        )
        users = [u for u in users if u not in ("Administrator", "Guest")]
        users = frappe.get_all("User", filters={"name": ("in", users), "enabled": 1}, pluck="name")[:MAX_NOTIFY_USERS]
        subject = (
            frappe._("Chatbot enquiry added to Lead {0}") if existing else frappe._("New chatbot Lead {0}")
        ).format(lead.lead_name or lead.name)
        for user in users:
            frappe.get_doc(
                {
                    "doctype": "Notification Log",
                    "for_user": user,
                    "type": "Alert",
                    "subject": subject,
                    "document_type": "Lead",
                    "document_name": lead.name,
                    "from_user": frappe.session.user,
                }
            ).insert(ignore_permissions=True)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Chatbot - Lead notification")


def for_model(result):
    """The part of a result the public chat model may see: no Lead name, nor whether it existed."""
    return {key: result[key] for key in ("success", "error", "message") if key in result}


def _refusal(error, message):
    return {"success": False, "error": error, "message": message}


def _clean(value):
    return " ".join((value or "").split())[:MAX_FIELD_CHARS]


def check_contact(full_name, email):
    """(full_name, email, None) when usable, else (None, None, refusal)."""
    full_name = _clean(full_name)
    if not full_name:
        return None, None, _refusal(
            "Full name is required", "I need your full name to proceed. Could you please share it?"
        )
    email = (email or "").strip().lower()
    if not email:
        return None, None, _refusal(
            "Email is required", "I need your email address so our team can follow up. Could you share it?"
        )
    if not EMAIL_PATTERN.match(email) or len(email) > MAX_FIELD_CHARS:
        return None, None, _refusal(
            "Invalid email format", f"The email '{email}' looks a bit off. Could you double-check it for me?"
        )
    return full_name, email, None


# ── the leads ─────────────────────────────────────────────────────────────────


def save_crm_lead(
    full_name, email, company_name="", phone="", summary="", conversation=None, trail=None, fill_existing=True
):
    """Create or update the ERPNext Lead. Returns a dict with a message for the visitor.
    `trail` is an extra reference for the note, such as a Flow session. With `fill_existing`
    off, a Lead that already exists only gets the note: a visitor who knows someone's email
    must not be able to change that Lead's phone or company."""
    if not frappe.db.exists("DocType", "Lead"):
        return _refusal(
            "Lead doctype not available on this site",
            "I'm having trouble saving your details. Please email us directly.",
        )
    full_name, email, refusal = check_contact(full_name, email)
    if refusal:
        return refusal
    # Lead.company_name is mandatory here; the visitor's name also gives a sensible Customer
    # if the Lead is converted later (upstream 42a0a78)
    company_name = _clean(company_name) or full_name
    # keep the number as given, minus spacing: guessing a dialling code corrupts more than it fixes
    phone = re.sub(r"[\s\-()]", "", phone or "")[:30]

    page_url = _page_url(conversation)
    summary = (summary or "").strip()[:MAX_SUMMARY_CHARS] or _visitor_summary(conversation)
    if not summary:
        summary = "No specific requirement stated, visitor left their contact details in chat."
    note = _note_html(summary, conversation, page_url)
    if trail:
        note += f"<p><small>{frappe.utils.escape_html(trail)}</small></p>"

    existing = find_existing_lead(email, phone)
    if existing:
        lead = frappe.get_doc("Lead", existing)
        _append_note(lead, note)
        if fill_existing and phone and not lead.mobile_no:
            lead.mobile_no = phone
        if fill_existing and company_name and not lead.company_name:
            lead.company_name = company_name
        lead.save(ignore_permissions=True)
    else:
        name_parts = full_name.split()
        lead = frappe.get_doc(
            {
                "doctype": "Lead",
                "lead_name": full_name,
                "first_name": name_parts[0],
                "last_name": " ".join(name_parts[1:]),
                "email_id": email,
                "company_name": company_name,
                "status": "Lead",
            }
        )
        source_field, source_value = ensure_lead_source()
        if source_field:
            lead.set(source_field, source_value)
        if phone:
            lead.mobile_no = phone
        company = _default_company()
        if company:
            lead.company = company
        if page_url and lead.meta.has_field("source_web_page"):
            lead.source_web_page = page_url[:140]
        if conversation and lead.meta.has_field("custom_conversation"):
            lead.custom_conversation = conversation
        _append_note(lead, note)
        lead.insert(ignore_permissions=True)

    _add_transcript_comment(lead, conversation, page_url)
    _close_conversation(conversation)
    notify_sales(lead, bool(existing))
    first = full_name.split()[0]
    return {
        "success": True,
        "lead": lead.name,
        "existing": bool(existing),
        "email": email,
        "conversation": conversation,
        # the same words for a known and a new email: a visitor must not learn who is in the CRM
        "message": f"Thank you, {first}! I've passed your details to our team. They'll reach out to you at {email} shortly.",
    }


def save_chatbot_lead(full_name, email, company_name="", bot_settings=None, conversation=None):
    """Create the chat-side Chatbot Lead, once per email and bot."""
    full_name, email, refusal = check_contact(full_name, email)
    if refusal:
        return refusal
    company_name = _clean(company_name)
    bot_settings = bot_settings or frappe.db.get_value(
        "Chatbot Settings", {"enabled": 1}, "name", order_by="creation desc"
    )
    if not bot_settings:
        return _refusal(
            "No active chatbot configuration found",
            "I'm having trouble saving your information. Please contact us directly.",
        )
    first = full_name.split()[0]
    # the same words for a known and a new email
    saved = f"Thank you, {first}! I've saved your details. Our team will reach out to you at {email}."
    existing = frappe.db.exists("Chatbot Lead", {"email": email, "bot_settings": bot_settings})
    if existing:
        return {
            "success": True,
            "lead_name": existing,
            "existing": True,
            "message": saved,
        }
    lead = frappe.get_doc(
        {
            "doctype": "Chatbot Lead",
            "full_name": full_name,
            "email": email,
            "company_name": company_name,
            "status": "New",
            "bot_settings": bot_settings,
            "conversation": conversation,
        }
    ).insert(ignore_permissions=True)
    return {
        "success": True,
        "lead_name": lead.name,
        "existing": False,
        "message": saved,
    }
