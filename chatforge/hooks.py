app_name = "chatforge"
app_title = "Chatforge"
app_publisher = "FinByz Tech Pvt Ltd"
app_description = "Website AI chatbot for Frappe and ERPNext: answers from your knowledge base, saves leads, embeds on any site. Runs on FinByzAI."
app_email = "info@finbyz.tech"
app_license = "gpl-3.0"

# Apps
# ------------------


# Each item in the list will be shown as an app in the apps page
required_apps = ["frappe/erpnext", "finbyz/finbyzai"]

# FinByzAI Studio shows, on each knowledge base, what reads it
finbyzai_knowledge_users = ["chatforge.api.knowledge_users"]

add_to_apps_screen = [
	{
		"name": "chatforge",
		"logo": "/assets/chatforge/images/chatforge-logo.svg",
		"title": "Chatforge",
		"route": "/app/chatbot-settings",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/chatforge/css/chatforge.css"
# app_include_js = "/assets/chatforge/js/chatforge.js"

# include js, css files in header of web template
# DISABLED: For SaaS, widget loads via embed code on external sites, not auto-included
# web_include_css = "/assets/chatforge/css/saas_widget.css"
# web_include_js = "/assets/chatforge/js/saas_widget.js"

# Search Overlay - injected on all website pages
web_include_css = "/assets/chatforge/css/search_overlay.css"
web_include_js = "/assets/chatforge/js/search_overlay.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "chatforge/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "chatforge/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "chatforge.utils.jinja_methods",
# 	"filters": "chatforge.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "chatforge.install.before_install"
# after_install = "chatforge.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "chatforge.uninstall.before_uninstall"
# after_uninstall = "chatforge.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "chatforge.utils.before_app_install"
# after_app_install = "chatforge.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "chatforge.utils.before_app_uninstall"
# after_app_uninstall = "chatforge.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "chatforge.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
    # Webhook sync disabled - uncomment below to re-enable
    # "cron": {
    #     "*/5 * * * *": [
    #         "chatforge.api.sync_leads_to_webhooks"
    #     ]
    # },
    # "daily": [
    #     "chatforge.tasks.daily"
    # ],
    # "hourly": [
    #     "chatforge.tasks.hourly"
    # ],
    # "weekly": [
    #     "chatforge.tasks.weekly"
    # ],
    # "monthly": [
    #     "chatforge.tasks.monthly"
    # ],
}

# Testing
# -------

# before_tests = "chatforge.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "chatforge.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "chatforge.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["chatforge.utils.before_request"]
# after_request = ["chatforge.utils.after_request"]

# Job Events
# ----------
# before_job = ["chatforge.utils.before_job"]
# after_job = ["chatforge.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"chatforge.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }


fixtures = [
    {
        "dt": "AI Agent",
        "filters": [
            ["name", "=", "Chatbot Prompt Generator"]
        ],
    },
    {
        "dt": "AI Tool",
        "filters": [
            ["name", "in", ["Create Chatbot Lead", "Extract content from url", "Create CRM Lead"]]
        ],
    }
]
# Tools for Flow agents (FinByzAI hub)
flow_agents = ["chatforge.chatbot.flow_agents.agents"]
flow_tools = [
	"chatforge.chatbot.flow_tools.create_crm_lead",
	"chatforge.chatbot.flow_tools.create_chatbot_lead",
]
