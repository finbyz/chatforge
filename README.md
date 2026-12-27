# Chatforge

Website AI chatbot for Frappe and ERPNext. Chatforge puts a chat widget on any website, answers visitors from
your own knowledge base, and saves the people who ask for contact as Leads in ERPNext. It is one of the small
engines that install on top of [FinByzAI](https://github.com/finbyz/finbyzai), the FinByz AI hub for Frappe.

Publisher: FinByz Tech Pvt Ltd. Licence: GPL v3.

## What it does

- **Chat widget for any site.** Each Chatbot Settings record gets its own API token and an embed snippet
  (one `<script>` tag). Paste it on WordPress, Shopify, Next.js or plain HTML. Bot name, avatar, welcome
  message, colours and position are set per bot.
- **Several bots on one site.** Each bot has its own token, allowed domains, AI Agent and Knowledge Base, so
  one Frappe site can serve chatbots for several websites.
- **Answers from your content.** Fetch a website's `sitemap.xml` (nested sitemap indexes are followed),
  pick the pages, and Chatforge loads them into the bot's FinByzAI Knowledge Base in background jobs. Each
  reply searches the knowledge base first and shares only links it found there.
- **Streaming replies.** The widget shows the answer as it is written; if the fast path fails, the bot
  falls back to the AI Agent's own loop so the visitor still gets an answer.
- **Lead capture.** After answering, the bot asks for one contact detail at a time. Leads are saved as an
  ERPNext **Lead** (source "Chatbot", with the chat transcript and a short summary in the notes; an existing
  Lead is matched by email or phone and gets a note instead of a duplicate) or as a **Chatbot Lead**, which
  can be sent on to a webhook URL.
- **Conversation history.** Every chat is stored as a Conversation with its messages, so your team can read
  what visitors asked.
- **Allowed domains.** The widget only works on the domains you list for that bot.
- **AI website search (optional).** Turn on Website Search in Chatbot Settings to add a search overlay to the
  Frappe website: results from website items, item groups, blog posts and web pages, with a short AI summary,
  a search log and cached results.
- **Prompt generator.** A "Chatbot Prompt Generator" AI Agent (shipped as a fixture) drafts a system prompt for
  a new bot from the business name and website.

## Works with the FinByzAI hub (Frappe Flow)

On Frappe 16 with FinByzAI, Chatforge also adds to the hub:

- Two Flow tools: **Create CRM Lead** and **Create Chatbot Lead** (the public lead tool has a daily cap per
  site and never changes an existing Lead's phone or company).
- An optional public **website bot** Flow agent and a switch to read facts from a Flow knowledge base.
  Both are off until you set them in `site_config.json`:

```json
{
  "chatforge_knowledge_source": "flow",
  "chatforge_flow_knowledge_base": "<name of your Flow knowledge base>",
  "chatforge_flow_model": "<optional model, default anthropic/claude-haiku-5-5>",
  "chatforge_trusted_proxies": ["<optional: address of a website server that passes chat requests on and sets X-Real-IP>"],
  "chatforge_messages_per_hour": 10,
  "chatforge_messages_per_day": 50,
  "chatforge_bot_messages_per_hour": 100
}
```

The three message limits are optional: how many messages one visitor may send in an hour and in a day,
and how many all visitors of one bot may send in an hour. The values shown are the defaults.

The website bot uses the System Prompt of your first enabled Chatbot Settings (or its AI Agent's system
message) as its instructions. Without a knowledge base name or instructions it is not declared.

## Requirements

- Frappe 16 and ERPNext 16
- [FinByzAI](https://github.com/finbyz/finbyzai) (AI Agent, Knowledge Base, vector store and model keys live
  there)
- Python 3.14

## Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/finbyz/finbyzai.git --branch version-16
bench get-app https://github.com/finbyz/chatforge.git --branch version-16
bench --site your-site install-app finbyzai
bench --site your-site install-app chatforge
```

Set up a model provider and a vector store in FinByzAI first.

## Set-up

1. Open **Chatbot Settings** and add a new record: bot name, website URL, colours, and the **Allowed Domains**
   where the widget may run. Save. Chatforge creates the API token, an AI Agent and an empty Knowledge Base.
2. Enter the website's sitemap URL and click **Fetch Sitemap**. Tick the pages you want and click
   **Process Selected URLs**.
3. Adjust the bot's system prompt in the linked **AI Agent** if needed.
4. Click **Get Embed Code**, copy the snippet and paste it before `</body>` on your website.

Leads appear under **Lead** (ERPNext) or **Chatbot Lead**; chats under **Conversation**.

## Contributing

The app uses `pre-commit` (ruff, eslint, prettier, pyupgrade).

```bash
cd apps/chatforge
pre-commit install
```

## Support

FinByz Tech Pvt Ltd, https://finbyz.tech/contact

## Licence

GNU General Public License v3.0. See `license.txt`.
