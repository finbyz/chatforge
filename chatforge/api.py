"""
Chatbot SaaS API Endpoints
==========================
Production-ready endpoints with:
- Domain validation and security
- IP address and geolocation capture
- Visitor metadata extraction
- AI Agent integration via AgentService
- System prompt and Knowledge Base support
"""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint
from frappe.utils.html_utils import sanitize_html
import json
import re
import requests
from urllib.parse import urlparse

from chatforge.visitor import by_visitor

# ═══════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

def get_visitor_ip():
    """
    Get the real IP address of the visitor.
    Handles proxies, load balancers, and CDNs.
    """
    headers = frappe.request.headers if frappe.request else {}
    
    # Check common proxy headers (in order of reliability)
    ip_headers = [
        'CF-Connecting-IP',      # Cloudflare
        'X-Real-IP',             # Nginx proxy
        'X-Forwarded-For',       # Standard proxy header
        'True-Client-IP',        # Akamai
    ]
    
    for header in ip_headers:
        ip = headers.get(header)
        if ip:
            # X-Forwarded-For can contain multiple IPs, get the first (client)
            if ',' in ip:
                ip = ip.split(',')[0].strip()
            return ip
    
    # Fallback to remote_addr
    return frappe.request.remote_addr if frappe.request else None


def get_visitor_metadata():
    """
    Extract all available metadata from the request.
    Useful for analytics, lead generation, and personalization.
    """
    headers = frappe.request.headers if frappe.request else {}
    
    metadata = {
        "ip_address": get_visitor_ip(),
        "user_agent": headers.get('User-Agent', ''),
        "referer": headers.get('Referer', ''),
        "origin": headers.get('Origin', ''),
        "accept_language": headers.get('Accept-Language', ''),
        "timestamp": frappe.utils.now_datetime().isoformat(),
    }
    
    # Parse user agent for device/browser info (basic)
    ua = metadata["user_agent"].lower()
    if 'mobile' in ua or 'android' in ua or 'iphone' in ua:
        metadata["device_type"] = "mobile"
    elif 'tablet' in ua or 'ipad' in ua:
        metadata["device_type"] = "tablet"
    else:
        metadata["device_type"] = "desktop"
    
    # Try to identify browser
    if 'chrome' in ua and 'edg' not in ua:
        metadata["browser"] = "Chrome"
    elif 'firefox' in ua:
        metadata["browser"] = "Firefox"
    elif 'safari' in ua and 'chrome' not in ua:
        metadata["browser"] = "Safari"
    elif 'edg' in ua:
        metadata["browser"] = "Edge"
    else:
        metadata["browser"] = "Other"
    
    return metadata


def validate_domain(token):
    """
    Validate that the request Origin is in the allowed_domains list.
    Returns: (is_valid, config_name or None, error_message or None)
    """
    origin = frappe.request.headers.get('Origin', '') or frappe.request.headers.get('Referer', '')
    
    if not origin:
        # Allow same-origin requests (no Origin header means same-site)
        return True, None, None
    
    # Parse the origin to get just the domain
    try:
        parsed = urlparse(origin)
        request_domain = parsed.netloc.lower()
        if ':' in request_domain:
            request_domain = request_domain.split(':')[0]  # Remove port
    except:
        request_domain = origin.lower()
    
    # Get the config for this token (use db.sql to bypass permissions)
    config_name = frappe.db.get_value("Chatbot Settings", {"api_token": token, "enabled": 1}, "name")
    if not config_name:
        return False, None, "Invalid token or chatbot disabled"
    
    # Get allowed domains using SQL to bypass permissions
    allowed_domains = frappe.db.sql("""
        SELECT domain FROM `tabChatbot Allowed Domain`
        WHERE parent = %s
    """, (config_name,), as_list=True)
    allowed_domains = [d[0] for d in allowed_domains] if allowed_domains else []
    
    # Check if request domain matches any allowed domain
    for allowed in allowed_domains:
        allowed = allowed.lower().strip()
        # Support wildcard subdomains (*.example.com)
        if allowed.startswith('*.'):
            base_domain = allowed[2:]
            if request_domain == base_domain or request_domain.endswith('.' + base_domain):
                return True, config_name, None
        elif request_domain == allowed:
            return True, config_name, None
    
    # If no domains configured, allow all (for testing)
    if not allowed_domains:
        return True, config_name, None
    
    return False, config_name, f"Domain {request_domain} not allowed"


# chat ids are made in the browser: only a plain string may be used to look one up, because
# Frappe reads a JSON object or list from the request as filters that match any record
SESSION_ID = re.compile(r"[A-Za-z0-9_.:-]{1,140}")


def _is_session_id(value):
    return isinstance(value, str) and bool(SESSION_ID.fullmatch(value))


def _origin_allowed(token):
    """The bot's Allowed Domains, as get_config applies them. Without a web request (tests, console)
    there is nothing to check."""
    return not getattr(frappe.local, "request", None) or validate_domain(token)[0]


def get_config_doc(token):
    """
    Get the full Chatbot Settings document for a token.
    Uses ignore_permissions=True because requests are from Guest users.
    """
    if not isinstance(token, str):
        return None
    config_name = frappe.get_value("Chatbot Settings", {"api_token": token, "enabled": 1}, "name")
    if not config_name:
        return None
    return frappe.get_doc("Chatbot Settings", config_name, ignore_permissions=True)


# ═══════════════════════════════════════════════════════════════════════════
# API ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════

@frappe.whitelist(allow_guest=True)
def get_config(token=None):
    """
    Get chatbot configuration for a given API token.
    Returns widget configuration for display.
    """
    
    if not token:
        frappe.local.response['http_status_code'] = 400
        return {"error": "Token required", "valid": False}
    
    # Validate domain
    is_valid, config_name, error = validate_domain(token)
    if not is_valid and error:
        frappe.local.response['http_status_code'] = 403
        return {"error": error, "valid": False}
    
    settings = frappe.db.get_value(
        "Chatbot Settings",
        {"api_token": token, "enabled": 1},
        ["bot_name", "welcome_message", "primary_color", "secondary_color", "widget_position", "bot_avatar"],
        as_dict=True
    )
    
    if not settings:
        frappe.local.response['http_status_code'] = 401
        return {"error": "Invalid token or chatbot disabled", "valid": False}
    
    settings["valid"] = True
    return settings


@frappe.whitelist(allow_guest=True)
def get_active_config():
    """
    Get the first active Chatbot Settings for same-site widgets.
    No token required - used when widget is embedded on the same Frappe site.
    """
    
    settings = frappe.db.get_value(
        "Chatbot Settings",
        {"enabled": 1},
        ["name", "bot_name", "welcome_message", "primary_color", "secondary_color", "widget_position", "api_token", "bot_avatar"],
        as_dict=True,
        order_by="creation asc"
    )
    
    if not settings:
        return {"error": "No active chatbot configured", "valid": False}
    
    settings["valid"] = True
    return settings


# Limits: each chat session, each visitor address (see chatforge.visitor for visitors who come
# through the website's proxy), and all visitors of one bot together, to bound AI cost.
MAX_PER_BOT_HOUR = 2000
MAX_QUERY_CHARS = 2000
MAX_HISTORY_TURNS = 20
# the history comes from the browser and is sent to the model, so its size is a cost limit
MAX_TURN_CHARS = 6000
MAX_HISTORY_CHARS = 30000


def _prepare_turn(token, session_id, query, history, page_url):
    """Validate a chat request and open its session.

    Returns (config, session_name, chat_history), or a response dict when the request is refused.
    """
    if not token or not session_id or not query:
        return {"success": False, "response": "Missing parameters."}
    if not _is_session_id(session_id) or not isinstance(query, str):
        return {"success": False, "response": "Invalid request."}
    if len(query) > MAX_QUERY_CHARS:
        return {"success": False, "response": f"Please keep your message under {MAX_QUERY_CHARS} characters."}

    config = get_config_doc(token)
    if not config:
        return {"success": False, "response": "Invalid token."}
    if not _origin_allowed(token):
        return {"success": False, "response": "This website is not allowed to use this chatbot."}

    owner = frappe.db.get_value("Conversation", session_id, "bot_settings")
    if owner and owner != config.name:
        return {"success": False, "response": "Invalid request."}

    # only a web address is kept: it is copied onto the Lead
    if not (isinstance(page_url, str) and page_url.startswith(("http://", "https://"))):
        page_url = None

    # Ensure session exists (Hardened for concurrency)
    session_name = ensure_session(session_id, config.name, page_url and page_url[:500])

    chat_history = []
    if history:
        try:
            chat_history = json.loads(history) if isinstance(history, str) else history
        except json.JSONDecodeError:
            chat_history = []
    if not isinstance(chat_history, list):
        chat_history = []
    return config, session_name, _bounded_history(chat_history)


def _bounded_history(turns):
    """The newest turns that are well formed and fit the size limits, oldest first."""
    kept, size = [], 0
    for turn in reversed(turns[-MAX_HISTORY_TURNS:]):
        if not isinstance(turn, dict) or not isinstance(turn.get("content"), str):
            continue
        content = turn["content"][:MAX_TURN_CHARS]
        size += len(content)
        if size > MAX_HISTORY_CHARS:
            break
        kept.append({"role": turn.get("role", "user"), "content": content})
    return kept[::-1]


def _finish_turn(config, session_name, query, ai_response):
    """Save both messages and bump the stats (the widget no longer calls save_message)."""
    try:
        save_message_batch(session_name, [
            {"content": query, "sender": "User"},
            {"content": str(ai_response), "sender": "Bot"}
        ])
        # counted in the database, so chats that finish together are all counted
        frappe.db.sql(
            "UPDATE `tabChatbot Settings` SET total_messages = IFNULL(total_messages, 0) + 2 WHERE name = %s",
            (config.name,),
        )
        frappe.db.commit()
    except Exception as e:
        frappe.log_error(f"Post-AI update error: {str(e)}", "Chatbot SaaS")


@frappe.whitelist(allow_guest=True)
@by_visitor
@rate_limit(key="session_id", limit=30, seconds=10 * 60)
@rate_limit(limit=300, seconds=60 * 60)
@rate_limit(key="token", limit=MAX_PER_BOT_HOUR, seconds=60 * 60, ip_based=False)
def send_message(token=None, session_id=None, query=None, history=None, page_url=None):
    """
    Process a user message through the AI Agent.
    Returns AI response with full context.

    Args:
        token: API token for the chatbot
        session_id: Session identifier
        query: Current user message
        history: JSON string of chat history [{"role": "user"|"bot", "content": "..."}]
        page_url: URL of the page where chat is happening
    """
    try:
        prepared = _prepare_turn(token, session_id, query, history, page_url)
        if isinstance(prepared, dict):
            return prepared
        config, session_name, chat_history = prepared

        ai_response = call_ai_agent(config, query, session_id=session_name, chat_history=chat_history)
        _finish_turn(config, session_name, query, ai_response)

        return {
            "success": True,
            "response": ai_response,
            "session_id": session_id
        }

    except Exception as e:
        frappe.log_error(f"send_message error: {str(e)}\n{frappe.get_traceback()}", "Chatbot SaaS")
        return {"success": False, "response": "An error occurred."}


STREAM_HEADERS = {
    "Cache-Control": "no-store",
    # nginx (ERP and website) must pass each line through as it is written
    "X-Accel-Buffering": "no",
}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@by_visitor
@rate_limit(key="session_id", limit=30, seconds=10 * 60)
@rate_limit(limit=300, seconds=60 * 60)
@rate_limit(key="token", limit=MAX_PER_BOT_HOUR, seconds=60 * 60, ip_based=False)
def send_message_stream(token=None, session_id=None, query=None, history=None, page_url=None):
    """Same as send_message, but the reply is streamed as it is written.

    The body is newline-delimited JSON: {"type": "delta", "text": ...} lines while the
    model writes, then one {"type": "done", "success", "response", "session_id"} line
    carrying the full reply (which is what gets saved). Frappe keeps the request's
    site and database open until the body has been sent, so the generator can still
    save messages and create leads.
    """
    from werkzeug.wrappers import Response

    def line(event):
        return json.dumps(event, ensure_ascii=False) + "\n"

    try:
        prepared = _prepare_turn(token, session_id, query, history, page_url)
    except Exception as e:
        frappe.log_error(f"send_message_stream error: {str(e)}\n{frappe.get_traceback()}", "Chatbot SaaS")
        prepared = {"success": False, "response": "An error occurred."}
    if isinstance(prepared, dict):
        return Response(line({"type": "done", **prepared}), mimetype="application/x-ndjson", headers=STREAM_HEADERS)

    config, session_name, chat_history = prepared

    def events():
        parts = []
        success = True
        try:
            for delta in _reply_deltas(config, query, session_name, chat_history):
                parts.append(delta)
                yield line({"type": "delta", "text": delta})
        except Exception as e:
            frappe.log_error(f"send_message_stream error: {str(e)}\n{frappe.get_traceback()}", "Chatbot SaaS")
            success = bool(parts)
        final = "".join(parts).strip()
        if not final:
            final = "I'm having trouble with the AI service. Please try again later." if not success else \
                "I'm sorry, I couldn't generate a response. Please try again."
        _finish_turn(config, session_name, query, final)
        yield line({"type": "done", "success": success, "response": final, "session_id": session_id})

    return Response(events(), mimetype="application/x-ndjson", headers=STREAM_HEADERS)


@frappe.whitelist(allow_guest=True)
def get_history(token=None, session_id=None, limit=50):
    """
    Get chat history for a session.
    """
    if not token or not _is_session_id(session_id):
        return []
    
    config = get_config_doc(token)
    if not config or not _origin_allowed(token):
        return []
    
    # Only return a conversation that belongs to this token's bot
    if frappe.db.get_value("Conversation", session_id, "bot_settings") != config.name:
        return []
    
    session = frappe.get_doc("Conversation", session_id)
    
    messages = []
    for msg in session.messages[-min(max(cint(limit) or 50, 1), 200):]:
        messages.append({
            "content": msg.content,
            "sender": msg.sender,
            "timestamp": str(msg.timestamp)
        })
    
    return messages


# ═══════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS - SESSION & MESSAGE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def ensure_session(session_id, settings_name, page_url=None):
    """
    Get or create a Chatbot Session. Safe for concurrent Guest requests.
    """
    if frappe.db.exists("Conversation", session_id):
        return session_id
    
    # Capture metadata
    metadata = get_visitor_metadata()
    if page_url: metadata["page_url"] = page_url
    
    # Build session data
    session_data = {
        "doctype": "Conversation",
        "session_id": session_id,
        "bot_settings": settings_name,
        "status": "Active"
    }
    
    meta = frappe.get_meta("Conversation")
    if meta.has_field("metadata"):
        session_data["metadata"] = json.dumps(metadata)
    if meta.has_field("visitor_fingerprint"):
        session_data["visitor_fingerprint"] = metadata.get("ip_address")
    
    # Create session with IntegrityError handling for concurrent hits
    try:
        session = frappe.get_doc(session_data)
        session.insert(ignore_permissions=True)
        frappe.db.set_value(
            "Chatbot Settings", settings_name, "total_sessions",
            frappe.db.count("Conversation", {"bot_settings": settings_name}), update_modified=False,
        )
        frappe.db.commit() # Essential call to lock the name for other threads
        return session_id
    except frappe.exceptions.DuplicateEntryError:
        # Another request created it same-millisecond, that's fine
        return session_id
    except Exception as e:
        frappe.log_error(f"Session creation error for {session_id}: {str(e)}", "Chatbot SaaS")
        return session_id # Fallback to return the ID anyway if it exists now


def save_message_batch(session_name, messages):
    """
    Saves a batch of messages using raw SQL for maximum concurrency safety.
    Bypasses TimestampMismatchErrors by avoiding document-level locks.
    """
    try:
        from frappe.model.naming import make_autoname
        from frappe.utils import now_datetime
        
        now = now_datetime()
        # number the rows: chats are read back in idx order
        last_idx = frappe.db.sql(
            "SELECT MAX(idx) FROM `tabConversation Message` WHERE parent = %s AND parenttype = 'Conversation'",
            (session_name,),
        )[0][0] or 0

        for idx, msg in enumerate(messages, start=last_idx + 1):
            # this insert skips the ORM, so clean HTML here as a document save would
            content = str(msg["content"] or "")
            if "<" in content or ">" in content:
                content = sanitize_html(content)

            # Generate a new random name for the message child record
            # Conversation Message usually doesn't have a specific naming rule, 
            # so we use a hex hash or random string.
            msg_name = make_autoname("hash")
            
            frappe.db.sql("""
                INSERT INTO `tabConversation Message` 
                (name, creation, modified, modified_by, owner, docstatus, idx, 
                 sender, content, timestamp, parent, parentfield, parenttype)
                VALUES (%s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, %s, %s)
            """, (
                msg_name, now, now, "Administrator", "Administrator", idx,
                msg["sender"], content, now,
                session_name, "messages", "Conversation"
            ))

        # the Conversation list is sorted by modified: bring a chat with new messages to the top
        if messages:
            frappe.db.sql(
                "UPDATE `tabConversation` SET modified = %s WHERE name = %s", (now, session_name)
            )

        frappe.db.commit()
    except Exception as e:
        # Truncate error for Error Log Title field (140 char limit fallback)
        err_msg = str(e)[:100]
        frappe.log_error(f"SQL Message Save Error: {err_msg}", "Chatbot SaaS")


# ═══════════════════════════════════════════════════════════════════════════
# AI INTEGRATION - DIRECT & ROBUST
# ═══════════════════════════════════════════════════════════════════════════

KB_RESULTS = 5
KB_RESULT_CHARS = 1500
MAX_TOOL_ROUNDS = 4


def call_ai_agent(config, query, session_id=None, chat_history=None):
    """Reply to one chat message (the whole text at once). See _reply_deltas."""
    return "".join(_reply_deltas(config, query, session_id, chat_history)).strip() or \
        "I'm sorry, I couldn't generate a response. Please try again."


def _reply_deltas(config, query, session_id=None, chat_history=None):
    """Yield the reply as it is written.

    With the direct engine switched on (see _direct_engine) that writes the reply. Otherwise,
    or when it fails before the first word, the AI Agent paths below do.

    Fast path: search the Knowledge Base first and give the results to the model, so a
    normal reply is one model call instead of two (decide to search, then answer), and
    stream the model's text. If anything fails before the first word, fall back to the
    AI Agent's own loop (_call_ai_agent_legacy) so the visitor still gets an answer.
    """
    started = False
    direct = _direct_engine()
    if direct:
        try:
            for delta in direct.stream_reply(config, query, session_id, chat_history):
                started = True
                yield delta
            return
        except Exception:
            if started:
                raise
            frappe.log_error(f"Chatbot direct reply failed, using the AI Agent\n{frappe.get_traceback()}", "Chatbot SaaS")
    try:
        for delta in _stream_reply(config, query, session_id, chat_history):
            started = True
            yield delta
    except Exception:
        if started:
            raise
        frappe.log_error(f"Chatbot fast path failed, using the agent loop\n{frappe.get_traceback()}", "Chatbot SaaS")
        yield _call_ai_agent_legacy(config, query, session_id=session_id, chat_history=chat_history)


def _direct_engine():
    """chatforge.flow_jobs.website_bot when site config `chatforge_reply_engine` is "direct", else
    None. That module writes the reply without the AI Agent doctype and logs its cost; the AI
    Agent path below stays as the fallback. A config switch, so it can be turned back at once."""
    if (frappe.conf.get("chatforge_reply_engine") or "").strip().lower() != "direct":
        return None
    try:
        from chatforge.flow_jobs import website_bot
    except Exception:
        frappe.log_error(f"Chatbot direct reply cannot be loaded\n{frappe.get_traceback()}", "Chatbot SaaS")
        return None
    return website_bot


def _agent_supports_fast_path(agent_doc):
    return not agent_doc.get("output_schema") and agent_doc.agent_type in (
        "ReAct Agent", "Conversational Agent", "Structured Chat Agent"
    )


# Visitors chat with the agent running as Administrator, so only these tools may run for them.
# Site config `chatforge_public_tools` (list of AI Tool names and tool names) adds more.
PUBLIC_TOOLS = ("Create CRM Lead", "Create Chatbot Lead", "create_crm_lead", "create_chatbot_lead")


def _public_tools():
    return set(PUBLIC_TOOLS) | set(frappe.conf.get("chatforge_public_tools") or [])


def _system_prompt(agent_doc):
    parts = [
        (m.content or "").strip()
        for m in agent_doc.messages or []
        if (m.get("type") or "system").lower() == "system" and (m.get("content_type") or "text") == "text"
    ]
    return "\n\n".join(p for p in parts if p)


def _knowledge_source():
    """Where the chatbot reads its facts: site config `chatforge_knowledge_source`, "flow" for the
    FinByzAI hub's Flow knowledge base named in `chatforge_flow_knowledge_base`, anything else (the default) for the AI Agent's own
    Knowledge Base. A config switch, so it can be turned back at once without a deploy."""
    return (frappe.conf.get("chatforge_knowledge_source") or "").strip().lower()


def _flow_knowledge_base():
    """Name of the Flow knowledge base to search: site config `chatforge_flow_knowledge_base`.
    No default, so each site points at its own base. None when it is not set."""
    return (frappe.conf.get("chatforge_flow_knowledge_base") or "").strip() or None


def _use_flow():
    return _knowledge_source() == "flow" and bool(_flow_knowledge_base())


def knowledge_users():
    """The chatbots that read the Flow knowledge base, for FinByzAI Studio (hook finbyzai_knowledge_users).
    `old_agent` names the AI Agent that writes the replies."""
    flow_base = _flow_knowledge_base() if _use_flow() else None
    return [
        {
            "knowledge_base": flow_base,
            "title": bot.bot_name or bot.name,
            "kind": "Website chatbot",
            "enabled": bot.enabled,
            "old_agent": bot.ai_agent,
        }
        for bot in frappe.get_all("Chatbot Settings", fields=["name", "bot_name", "enabled", "ai_agent"])
    ]


def _search_passages(agent_doc, search):
    """(url, text) passages for `search`, or None when there is nowhere to search.

    With the Flow source, a failed search falls back to the agent's Knowledge Base, so the
    visitor still gets an answer."""
    if _use_flow():
        try:
            from finbyzai.hub import flow_bridge

            hits = flow_bridge.knowledge_search([_flow_knowledge_base()], search, KB_RESULTS)
            return [(h.get("url") or "", h.get("text") or "") for h in hits]
        except Exception:
            frappe.log_error(
                f"Chatbot Flow knowledge search failed, using the agent's Knowledge Base\n{frappe.get_traceback()}",
                "Chatbot SaaS",
            )
    if not agent_doc.knowledge_base:
        return None
    store = frappe.get_doc("Knowledge Base", agent_doc.knowledge_base).get_vector_store()
    return [
        ((r.get("metadata") or {}).get("url") or "", r.get("content") or "")
        for r in store.search(search, k=KB_RESULTS) or []
    ]


def _kb_context(agent_doc, query, chat_history):
    """Knowledge Base results for this message, as a note for the model (None without a KB)."""
    if not agent_doc.knowledge_base and not _use_flow():
        return None
    search = query
    if len(query.split()) < 6:
        # "tell me more", "price?" - search with the previous question as well
        previous = next((m.get("content") for m in reversed(chat_history or []) if m.get("role") == "user"), None)
        if previous:
            search = f"{previous}\n{query}"
    try:
        passages = _search_passages(agent_doc, search)
    except Exception:
        frappe.log_error(f"Chatbot Knowledge Base search failed\n{frappe.get_traceback()}", "Chatbot SaaS")
        return None
    if passages is None:
        return None

    lines = [
        "KNOWLEDGE BASE RESULTS for the visitor's latest message. The search has already been run "
        "for you (you have no search tool). Use these for facts, and share only links listed here, as "
        "markdown links with a descriptive name. Never cite or number these results in your reply "
        "(no [1], [2], source lists or footnotes)."
    ]
    for url, content in passages:
        content = (content or "").strip()[:KB_RESULT_CHARS]
        lines.append(f"Source: {url}\n{content}" if url else content)
    if len(lines) == 1:
        lines.append("(No matching Knowledge Base content was found.)")
    return "\n\n".join(lines)


def _chunk_text(chunk):
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def _stream_reply(config, query, session_id=None, chat_history=None):
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    if not config.ai_agent:
        yield "AI Agent not configured. Please ensure the chatbot config has a linked AI Agent."
        return

    original_user = frappe.session.user
    frappe.set_user("Administrator")  # guest visitors need the agent's keys and KB
    frappe.local.chatbot_bot_settings = config.name
    if session_id:
        frappe.local.chatbot_conversation = session_id
    try:
        agent_doc = frappe.get_doc("AI Agent", config.ai_agent)
        if not _agent_supports_fast_path(agent_doc):
            raise ValueError(f"AI Agent type {agent_doc.agent_type} uses the agent loop")
        service = agent_doc.agent_service
        allowed = _public_tools()
        tools = [t for t in service.get_tools() if t.name != "kb_search" and t.name in allowed]
        llm = service.get_llm()
        model = llm.bind_tools(tools) if tools else llm
        tools_by_name = {t.name: t for t in tools}

        messages = [SystemMessage(content=_system_prompt(agent_doc))]
        context = _kb_context(agent_doc, query, chat_history)
        if context:
            messages.append(SystemMessage(content=context))
        for m in chat_history or []:
            content = (m.get("content") or "").strip()
            if content:
                messages.append(HumanMessage(content=content) if m.get("role") == "user" else AIMessage(content=content))
        messages.append(HumanMessage(content=query))

        for _ in range(MAX_TOOL_ROUNDS):
            merged = None
            for chunk in model.stream(messages):
                merged = chunk if merged is None else merged + chunk
                text = _chunk_text(chunk)
                if text:
                    yield text
            calls = (getattr(merged, "tool_calls", None) or []) if merged is not None else []
            if not calls:
                return
            messages.append(AIMessage(content=merged.content or "", tool_calls=calls))
            for call in calls:
                tool = tools_by_name.get(call.get("name"))
                try:
                    result = tool.invoke(call.get("args") or {}) if tool else f"Unknown tool {call.get('name')}"
                except Exception:
                    frappe.log_error(f"Chatbot tool {call.get('name')} failed\n{frappe.get_traceback()}", "Chatbot SaaS")
                    result = "Tool error: the action could not be completed"
                messages.append(ToolMessage(content=str(result), tool_call_id=call.get("id") or call.get("name") or "tool"))
    finally:
        for attr in ("chatbot_bot_settings", "chatbot_conversation"):
            if hasattr(frappe.local, attr):
                delattr(frappe.local, attr)
        frappe.set_user(original_user)


def _call_ai_agent_legacy(config, query, session_id=None, chat_history=None):
    """
    Invokes AI using the linked AI Agent DocType.
    Passes chat history to enable conversational memory across messages.
    
    Args:
        config: Chatbot Settings document
        query: Current user message
        session_id: Session identifier for context
        chat_history: List of previous messages [{"role": "user"|"bot", "content": "..."}]
    """
    if not config:
        return "AI config missing."
    
    # Check if AI Agent is linked
    if not config.ai_agent:
        return "AI Agent not configured. Please ensure the chatbot config has a linked AI Agent."
    
    # Elevation for guest access to keys/KB
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    
    # Set context for tools (bot_settings and conversation)
    frappe.local.chatbot_bot_settings = config.name
    if session_id:
        frappe.local.chatbot_conversation = session_id
    
    try:
        # Get the linked AI Agent
        agent_doc = frappe.get_doc("AI Agent", config.ai_agent)
        
        extra = [row.tool for row in agent_doc.get("tools") or [] if row.tool not in _public_tools()]
        if extra:
            frappe.log_error(
                f"AI Agent {config.ai_agent} has tools a visitor may not run: {', '.join(extra)}", "Chatbot SaaS"
            )
            return "I'm having trouble with the AI service. Please try again later."

        # Get AgentService instance (handles KB, system prompts, tools automatically)
        agent_service = agent_doc.agent_service
        
        # Format chat history for the AI agent
        # This provides conversational context so AI remembers previous messages
        formatted_history = ""
        if chat_history and len(chat_history) > 0:
            history_lines = []
            for msg in chat_history:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role == "user":
                    history_lines.append(f"User: {content}")
                elif role == "bot":
                    history_lines.append(f"Assistant: {content}")
            formatted_history = "\n".join(history_lines)
        
        # Build the query with history context
        # This ensures the AI has full conversation context
        if formatted_history:
            enhanced_query = f"""Previous conversation:
{formatted_history}

Current user message: {query}"""
        else:
            enhanced_query = query
        
        # Invoke with the enhanced query containing history
        response = agent_service.invoke(query=enhanced_query)
        
        # Normalize response
        if response is None:
            return "I'm sorry, I couldn't generate a response. Please try again."
        
        if isinstance(response, str):
            final = response
        elif isinstance(response, dict):
            final = response.get("output") or response.get("content") or str(response)
        elif hasattr(response, 'content'):
            final = str(response.content)
        elif hasattr(response, 'system_prompt'):
            # Handle structured output from prompt generator
            final = str(response.system_prompt)
        else:
            final = str(response)
        
        # Handle empty or whitespace-only responses
        final = final.strip() if final else ""
        if not final:
            return "I'm sorry, I couldn't generate a response. Please try again."
            
        return final
        
    except frappe.DoesNotExistError:
        frappe.log_error(f"AI Agent {config.ai_agent} not found for config {config.name}", "Chatbot SaaS")
        return "AI Agent configuration error. Please contact support."
    except Exception as e:
        frappe.log_error(f"AI Invoke Error: {str(e)}\n{frappe.get_traceback()}", "Chatbot SaaS")
        return "I'm having trouble with the AI service. Please try again later."
    finally:
        # Clean up context
        if hasattr(frappe.local, 'chatbot_bot_settings'):
            delattr(frappe.local, 'chatbot_bot_settings')
        if hasattr(frappe.local, 'chatbot_conversation'):
            delattr(frappe.local, 'chatbot_conversation')
        frappe.set_user(original_user)


def sync_leads_to_webhooks():
    """
    Scheduled job (runs every few minutes) to sync unsent leads to 
    the project's lead_webhook_url if configured.
    """
    try:
        # Get all leads that haven't been sent to a webhook yet
        unsent_leads = frappe.get_all(
            "Chatbot Lead",
            filters={"issent_to_webhook": 0},
            fields=["name", "full_name", "email", "company_name", "notes", "bot_settings"],
            limit=20
        )
        
        if not unsent_leads:
            return
            
        settings_cache = {} # Cache bot settings to avoid redundant DB calls
        
        for lead in unsent_leads:
            try:
                # 1. Get Webhook URL for this lead's project
                bot_name = lead.bot_settings
                if bot_name not in settings_cache:
                    settings_cache[bot_name] = frappe.db.get_value(
                        "Chatbot Settings", bot_name, "lead_webhook_url"
                    )
                
                webhook_url = settings_cache[bot_name]
                
                # 2. Silently skip if no webhook is configured
                if not webhook_url:
                    continue
                
                # 3. Prepare payload
                payload = {
                    "lead_id": lead.name,
                    "full_name": lead.full_name,
                    "email": lead.email,
                    "company_name": lead.company_name,
                    "notes": lead.notes,
                    "event": "new_lead",
                    "timestamp": frappe.utils.now()
                }
                
                # 4. Attempt to send
                response = requests.post(webhook_url, json=payload, timeout=10)
                
                # 5. On success, mark as sent
                if 200 <= response.status_code < 300:
                    frappe.db.set_value("Chatbot Lead", lead.name, "issent_to_webhook", 1)
                    frappe.db.commit()
                else:
                    # Log failure but continue with next lead
                    frappe.log_error(
                        f"Webhook failure ({lead.name}): HTTP {response.status_code}\n{response.text}",
                        "Chatbot Lead Sync"
                    )
                    
            except Exception as e:
                # Silently skip network errors/timeouts to retry in next cycle
                frappe.log_error(f"Lead sync error for {lead.name}: {str(e)}", "Chatbot Lead Sync")
                continue
                
    except Exception as e:
        frappe.log_error(f"Major Lead Sync Error: {str(e)}\n{frappe.get_traceback()}", "Chatbot Lead Sync")
