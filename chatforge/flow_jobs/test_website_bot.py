import json
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from chatforge import api
from chatforge.chatbot import flow_tools, leads
from chatforge.flow_jobs import website_bot

EMAIL = "test-inquiry-20261222@example.com"
PHONE = "+91 1234567890"
MODEL = "anthropic/claude-haiku-5-5"


def chunk(text):
	return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])


def response(text="", calls=(), prompt=100, completion=20, cached=0, cache_write=0):
	"""What litellm.stream_chunk_builder gives: the message and the usage of one call."""
	tool_calls = [
		SimpleNamespace(id=f"call_{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
		for i, (name, args) in enumerate(calls)
	]
	usage = SimpleNamespace(
		prompt_tokens=prompt,
		completion_tokens=completion,
		cache_creation_input_tokens=cache_write,
		prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
	)
	message = SimpleNamespace(content=text, tool_calls=tool_calls or None)
	return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


class TestWebsiteBot(IntegrationTestCase):
	def setUp(self):
		self.conversation = f"wb-test-{frappe.generate_hash(length=8)}"
		self.config = frappe._dict(name="CBS-TEST", system_prompt="You are the test bot. Never give prices.")
		frappe.local.conf.chatforge_flow_knowledge_base = "Website"
		self.sent = []  # the messages of every model call
		self.replies = []  # (chunks, built response) per model call, in order

	def tearDown(self):
		for key in ("chatforge_flow_knowledge_base", "chatforge_reply_engine", "chatforge_lead_tool"):
			frappe.local.conf.pop(key, None)

	def _completion(self, **kwargs):
		self.sent.append(kwargs)
		chunks, _built = self.replies[len(self.sent) - 1]
		if isinstance(chunks, Exception):
			raise chunks
		return iter(chunks)

	def _run(self, query="What do you offer?", history=None, passages=None):
		"""The whole reply, with the model, the search and the key mocked."""
		from finbyzai.hub import flow_bridge

		hits = passages if passages is not None else [{"url": "https://example.com/erp", "text": "We implement ERP."}]
		with ExitStack() as stack:
			stack.enter_context(patch("litellm.completion", self._completion))
			stack.enter_context(patch.object(website_bot, "_build", lambda chunks, messages: self.replies[len(self.sent) - 1][1]))
			stack.enter_context(patch.object(website_bot, "_cost", lambda response: 0.001))
			stack.enter_context(patch.object(flow_bridge, "litellm_kwargs", lambda model: {"model": model, "api_key": "x"}))
			self.search = stack.enter_context(patch.object(flow_bridge, "knowledge_search", return_value=hits))
			return "".join(website_bot.stream_reply(self.config, query, self.conversation, history))

	def _calls(self):
		return frappe.get_all(
			"AI Call",
			filters={"reference_doctype": "Conversation", "reference_name": self.conversation},
			fields=["status", "model", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
				"cost", "source", "engine", "agent", "purpose"],
			order_by="creation asc",
		)

	def test_inputs_reach_the_model_and_the_cost_is_logged(self):
		self.replies = [([chunk("We do "), chunk("ERP.")], response("We do ERP.", prompt=120, completion=7, cached=20))]
		history = [{"role": "user", "content": "Hi"}, {"role": "bot", "content": "Hello!"}, {"role": "bot", "content": " "}]
		self.assertEqual(self._run("What do you offer for factories today?", history), "We do ERP.")

		(sent,) = self.sent
		self.assertEqual(sent["model"], MODEL)
		self.assertTrue(sent["stream"])
		self.assertEqual([t["function"]["name"] for t in sent["tools"]], [website_bot.lead_tool()["function"]["name"]])
		roles = [m["role"] for m in sent["messages"]]
		self.assertEqual(roles, ["system", "system", "user", "assistant", "user"])
		self.assertEqual(sent["messages"][0]["content"], self.config.system_prompt)
		self.assertIn("Source: https://example.com/erp\nWe implement ERP.", sent["messages"][1]["content"])
		self.assertEqual(sent["messages"][-1]["content"], "What do you offer for factories today?")
		self.search.assert_called_once_with(["Website"], "What do you offer for factories today?", website_bot.KB_RESULTS)

		(call,) = self._calls()
		self.assertEqual((call.status, call.model, call.source, call.engine, call.purpose), ("Success", MODEL, "Other", "chatforge", "main"))
		self.assertEqual(call.agent, website_bot.AGENT)
		# cached tokens are counted once
		self.assertEqual((call.input_tokens, call.cache_read_tokens, call.output_tokens), (100, 20, 7))
		self.assertEqual(call.cost, 0.001)

	def test_short_message_is_searched_with_the_previous_question(self):
		self.replies = [([chunk("ok")], response("ok"))]
		self._run("price?", [{"role": "user", "content": "Tell me about ERPNext support"}, {"role": "bot", "content": "Sure."}])
		self.assertEqual(self.search.call_args.args[1], "Tell me about ERPNext support\nprice?")

	def test_no_search_results_are_said_to_the_model(self):
		self.replies = [([chunk("ok")], response("ok"))]
		self._run(passages=[])
		self.assertIn("No matching Knowledge Base content", self.sent[0]["messages"][1]["content"])

	def test_lead_tool_call_saves_with_the_conversation_then_answers(self):
		frappe.local.conf.chatforge_lead_tool = "crm"
		args = {"full_name": "Test Inquiry", "email": EMAIL, "phone": PHONE, "summary": "Wants ERP"}
		self.replies = [
			([], response("", calls=[("create_crm_lead", args)])),
			([chunk("Thank you, Test!")], response("Thank you, Test!")),
		]
		saved = {"success": True, "lead": "LEAD-1", "existing": False, "message": "Thank you, Test!"}
		with patch.object(leads, "save_crm_lead", return_value=saved) as save, patch.object(flow_tools, "_count") as count:
			self.assertEqual(self._run(EMAIL), "Thank you, Test!")
		save.assert_called_once_with("Test Inquiry", EMAIL, "", PHONE, "Wants ERP", self.conversation, fill_existing=False)
		count.assert_called_once()
		# the second call sees the tool call and its result
		second = self.sent[1]["messages"]
		self.assertEqual(second[-2]["tool_calls"][0]["function"]["name"], "create_crm_lead")
		self.assertEqual((second[-1]["role"], second[-1]["tool_call_id"]), ("tool", "call_0"))
		self.assertEqual(json.loads(second[-1]["content"]), {"success": True, "message": "Thank you, Test!"})
		self.assertEqual(len(self._calls()), 2)

	def test_chatbot_lead_tool_when_chosen(self):
		frappe.local.conf.chatforge_lead_tool = "chatbot"
		self.replies = [
			([], response("", calls=[("create_chatbot_lead", {"full_name": "Test Inquiry", "email": EMAIL})])),
			([chunk("Saved.")], response("Saved.")),
		]
		with patch.object(leads, "save_chatbot_lead", return_value={"success": False, "message": "no"}) as save:
			self._run(EMAIL)
		self.assertEqual(self.sent[0]["tools"][0]["function"]["name"], "create_chatbot_lead")
		save.assert_called_once_with("Test Inquiry", EMAIL, "", bot_settings="CBS-TEST", conversation=self.conversation)

	def test_lead_cap_refuses_without_saving(self):
		self.replies = [
			([], response("", calls=[("create_crm_lead", {"full_name": "Test Inquiry", "email": EMAIL})])),
			([chunk("Already passed on.")], response("Already passed on.")),
		]
		with patch.object(flow_tools, "_over_limit", return_value=True), patch.object(leads, "save_crm_lead") as save:
			self._run(EMAIL)
		save.assert_not_called()
		self.assertFalse(json.loads(self.sent[1]["messages"][-1]["content"])["success"])

	def test_bad_tool_arguments_do_not_break_the_reply(self):
		broken = response("", calls=[("create_crm_lead", {})])
		broken.choices[0].message.tool_calls[0].function.arguments = "{not json"
		self.replies = [([], broken), ([chunk("Sorry.")], response("Sorry."))]
		with patch.object(leads, "save_crm_lead") as save, patch.object(frappe, "log_error"):
			self.assertEqual(self._run(EMAIL), "Sorry.")
		save.assert_not_called()

	def test_not_ready_without_prompt_or_knowledge_base(self):
		self.config.system_prompt = " "
		with self.assertRaises(website_bot.NotReady):
			self._run()
		self.config.system_prompt = "Prompt"
		frappe.local.conf.pop("chatforge_flow_knowledge_base")
		with self.assertRaises(website_bot.NotReady):
			self._run()
		self.assertEqual(self.sent, [])

	def test_model_failure_is_raised_and_logged_as_failed(self):
		self.replies = [(RuntimeError("provider down"), None)]
		with self.assertRaises(RuntimeError):
			self._run()
		(call,) = self._calls()
		self.assertEqual(call.status, "Failed")

	def test_budget_stop_gives_the_try_later_line_without_a_model_call(self):
		from finbyzai.hub import ledger

		with patch.object(ledger, "check_budget", side_effect=ledger.BudgetExceeded("stop")), patch.object(frappe, "log_error"):
			self.assertEqual(self._run(), website_bot.STOPPED)
		self.assertEqual(self.sent, [])

	def test_usage_takes_cached_tokens_out_of_the_input(self):
		with patch.object(website_bot, "_cost", lambda response: None):
			usage = website_bot.usage_of(response(prompt=1000, completion=50, cached=300, cache_write=200))
		self.assertEqual(usage, {"input_tokens": 500, "output_tokens": 50, "cache_read_tokens": 300, "cache_write_tokens": 200, "cost": None})
		self.assertEqual(website_bot.usage_of(None), {})


class TestReplyEngineSwitch(IntegrationTestCase):
	"""chatforge.api picks the engine: off by default, and the AI Agent path is the fallback."""

	def setUp(self):
		self.config = frappe._dict(name="CBS-TEST", ai_agent="Agent", system_prompt="Prompt")

	def tearDown(self):
		frappe.local.conf.pop("chatforge_reply_engine", None)

	def _reply(self, direct):
		with patch.object(website_bot, "stream_reply", direct), patch.object(
			api, "_stream_reply", lambda *args: iter(["old"])
		), patch.object(frappe, "log_error") as log:
			text = "".join(api._reply_deltas(self.config, "Hi", "conv", []))
		return text, log

	def test_off_by_default(self):
		def direct(*args):
			raise AssertionError("the direct engine must not run")

		self.assertEqual(self._reply(direct)[0], "old")

	def test_on_uses_the_direct_engine_only(self):
		frappe.local.conf.chatforge_reply_engine = "direct"
		self.assertEqual(self._reply(lambda *args: iter(["new ", "reply"]))[0], "new reply")

	def test_failure_before_the_first_word_falls_back_to_the_ai_agent(self):
		frappe.local.conf.chatforge_reply_engine = "direct"

		def direct(*args):
			raise website_bot.NotReady("no prompt")
			yield

		text, log = self._reply(direct)
		self.assertEqual(text, "old")
		log.assert_called_once()

	def test_failure_after_the_first_word_does_not_start_a_second_reply(self):
		frappe.local.conf.chatforge_reply_engine = "direct"

		def direct(*args):
			yield "Half a "
			raise RuntimeError("stream broke")

		with self.assertRaises(RuntimeError):
			self._reply(direct)
