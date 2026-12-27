import random
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from chatforge.chatbot import flow_tools, leads

EMAIL = "flow-lead-test@example.com"


def ctx(session="test-session"):
	return SimpleNamespace(session_id=f"{session}-{frappe.generate_hash(length=6)}", user="Guest")


class TestFlowLeadTools(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.exists("DocType", "Lead"):
			self.skipTest("ERPNext Lead not installed")

	def test_new_lead_then_duplicate_by_phone(self):
		phone = f"+917{random.randint(10**8, 10**9 - 1)}"
		with patch.object(leads, "notify_sales") as notify:
			first = flow_tools.create_crm_lead.func("Flow Test", EMAIL, "Acme", f"{phone[:6]} {phone[6:]}", "Wants ERP", ctx=ctx())
			self.assertTrue(first["success"], first)
			self.assertNotIn("lead", first)
			name = frappe.db.get_value("Lead", {"email_id": EMAIL}, order_by="creation desc")
			lead = frappe.get_doc("Lead", name)
			self.assertEqual(lead.mobile_no, phone)
			# another email, same phone: the note goes on the same Lead
			second = flow_tools.create_crm_lead.func("Flow Test", "other-" + EMAIL, phone=phone, ctx=ctx())
		# the visitor cannot tell a known contact from a new one
		self.assertEqual(second["message"].replace("other-", ""), first["message"])
		self.assertFalse(frappe.db.exists("Lead", {"email_id": "other-" + EMAIL}))
		self.assertEqual(notify.call_count, 2)
		self.assertEqual(len(frappe.get_doc("Lead", name).notes), 2)

	def test_shared_placeholder_phone_does_not_merge(self):
		for i in range(2):
			frappe.get_doc({"doctype": "Lead", "lead_name": f"Shared {i}", "email_id": f"shared{i}-{EMAIL}", "mobile_no": "+910000000001"}).insert()
		self.assertIsNone(leads.find_existing_lead("nobody-" + EMAIL, "+910000000001"))

	def test_guest_input_is_checked(self):
		result = flow_tools.create_crm_lead.func("Flow Test", "not-an-email", ctx=ctx())
		self.assertFalse(result["success"])
		result = flow_tools.create_crm_lead.func("", EMAIL, ctx=ctx())
		self.assertFalse(result["success"])

	def test_session_limit(self):
		session = ctx()
		with patch.object(leads, "save_crm_lead", return_value={"success": True}) as save:
			for _ in range(flow_tools.MAX_PER_SESSION + 2):
				result = flow_tools.create_crm_lead.func("Flow Test", EMAIL, ctx=session)
		self.assertEqual(save.call_count, flow_tools.MAX_PER_SESSION)
		self.assertEqual(result["error"], "Too many leads in this chat")

	def test_refused_input_does_not_use_up_the_allowance(self):
		session = ctx()
		for _ in range(flow_tools.MAX_PER_SESSION + 2):
			self.assertFalse(flow_tools.create_crm_lead.func("Flow Test", "not-an-email", ctx=session)["success"])
		with patch.object(leads, "save_crm_lead", return_value={"success": True}) as save:
			flow_tools.create_crm_lead.func("Flow Test", EMAIL, ctx=session)
		save.assert_called_once()

	def test_the_whole_site_has_a_daily_cap_across_chats(self):
		with (
			patch.object(leads, "save_crm_lead", return_value={"success": True}) as save,
			patch.object(frappe, "conf", frappe._dict({"chatforge_flow_leads_per_day": 2})),
			patch.object(frappe.cache, "get", side_effect=lambda key: 2 if "_day:" in (key.decode() if isinstance(key, bytes) else str(key)) else 0),
		):
			result = flow_tools.create_crm_lead.func("Flow Test", EMAIL, ctx=ctx())
		save.assert_not_called()
		self.assertEqual(result["error"], "Too many leads in this chat")

	def test_a_visitor_cannot_change_an_existing_leads_phone_or_company(self):
		email = f"exists-{frappe.generate_hash(length=6)}-{EMAIL}"
		lead = frappe.get_doc({"doctype": "Lead", "lead_name": "Existing Person", "email_id": email}).insert()
		with patch.object(leads, "notify_sales"):
			result = flow_tools.create_crm_lead.func("Someone Else", email, "Evil Corp", "+919999999999", "hi", ctx=ctx())
		self.assertTrue(result["success"], result)
		self.assertNotIn("existing", result)
		lead.reload()
		self.assertFalse(lead.mobile_no)
		self.assertNotEqual(lead.company_name, "Evil Corp")
		self.assertEqual(len(lead.notes), 1)

	def test_runs_as_guest(self):
		frappe.set_user("Guest")
		try:
			with patch.object(leads, "notify_sales"):
				result = flow_tools.create_crm_lead.func("Guest Visitor", "guest-" + EMAIL, ctx=ctx())
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(result["success"], result)

	def test_notify_sales_writes_alerts(self):
		lead = frappe.get_doc({"doctype": "Lead", "lead_name": "Notify Test", "email_id": "notify-" + EMAIL}).insert()
		role = leads.NOTIFY_ROLE
		users = frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent")
		before = frappe.db.count("Notification Log", {"document_name": lead.name})
		leads.notify_sales(lead, existing=False)
		after = frappe.db.count("Notification Log", {"document_name": lead.name})
		if not [u for u in users if u not in ("Administrator", "Guest")]:
			self.skipTest(f"no user with role {role}")
		self.assertGreater(after, before)
