import unittest
from unittest.mock import Mock, patch

from travel_agent import config, llm


class LlmRetryTests(unittest.TestCase):
    def test_retries_only_zhipu(self):
        with patch.multiple(config, ZHIPU_API_KEY="z-key", LLM_RETRIES=1), \
             patch.object(llm.time, "sleep"), patch.object(llm.http_clients, "post") as post:
            post.side_effect = [
                Mock(status_code=429, json=lambda: {"error": {"message": "limited"}}),
                Mock(status_code=200, json=lambda: {"choices": [{"message": {"content": "重试成功"}}]}),
            ]
            message, usage = llm.chat([{"role": "user", "content": "测试"}], max_tokens=20)
        self.assertEqual(message["content"], "重试成功")
        self.assertEqual(usage["provider"], "zhipu")
        self.assertEqual(post.call_count, 2)
        for call in post.call_args_list:
            self.assertEqual(call.args[0], config.ZHIPU_BASE_URL + "/chat/completions")

    def test_no_key_stops_before_network(self):
        with patch.object(config, "ZHIPU_API_KEY", ""), \
             patch.object(llm.http_clients, "post") as post:
            with self.assertRaises(llm.LLMError) as err:
                llm.chat([])
        post.assert_not_called()
        self.assertIn("ZHIPU_API_KEY", str(err.exception))
        self.assertNotIsInstance(err.exception, llm.LLMUnavailable)

    def test_single_timeout_hands_off_immediately(self):
        for failure in (llm.requests.ReadTimeout("sensitive"), llm.requests.ConnectTimeout(),
                        llm.requests.ConnectionError(), Mock(status_code=408, json=lambda: {})):
            with self.subTest(failure=type(failure).__name__), \
                 patch.multiple(config, ZHIPU_API_KEY="mock", LLM_RETRIES=2), \
                 patch.object(llm.time, "sleep") as sleep, \
                 patch.object(llm.http_clients, "post", side_effect=[failure]) as post:
                with self.assertRaises(llm.LLMUnavailable) as err:
                    llm.chat([])
                self.assertNotIn("sensitive", str(err.exception))
                self.assertEqual(post.call_count, 1)
                sleep.assert_not_called()

    def test_temporary_http_errors_retry_then_hand_off(self):
        for code in (429, 500, 503):
            with self.subTest(code=code), patch.multiple(config, ZHIPU_API_KEY="mock", LLM_RETRIES=1), \
                 patch.object(llm.time, "sleep") as sleep, patch.object(llm.http_clients, "post") as post:
                post.return_value = Mock(status_code=code, json=lambda: {"error": "limited"})
                with self.assertRaises(llm.LLMUnavailable):
                    llm.chat([])
                self.assertEqual(post.call_count, 2)
                sleep.assert_called_once_with(1)

    def test_configuration_errors_are_not_temporary(self):
        for code in (400, 401, 402, 403, 404, 422):
            with self.subTest(code=code), patch.object(config, "ZHIPU_API_KEY", "mock"), \
                 patch.object(llm.http_clients, "post") as post:
                post.return_value = Mock(status_code=code, json=lambda: {"error": "sensitive"})
                with self.assertRaises(llm.LLMError) as err:
                    llm.chat([])
                self.assertNotIsInstance(err.exception, llm.LLMUnavailable)
                self.assertNotIn("sensitive", str(err.exception))
                self.assertEqual(post.call_count, 1)

    def test_invalid_service_response_hands_off(self):
        payloads = [ValueError("bad json"), None, [], {}, {"choices": []}, {"choices": ["invalid"]}]
        payloads.extend({"choices": [{"message": msg}]} for msg in (
            None, {}, {"content": []}, {"content": "  "}, {"tool_calls": [None]},
            {"tool_calls": [{"function": {"name": "geocode"}}]},
        ))
        for data in payloads:
            with self.subTest(data=data), patch.object(config, "ZHIPU_API_KEY", "mock"), \
                 patch.object(llm.http_clients, "post") as post:
                post.return_value = Mock(status_code=200, json=Mock(side_effect=[data]))
                with self.assertRaises(llm.LLMUnavailable):
                    llm.chat([])
                self.assertEqual(post.call_count, 1)

    def test_tool_only_response_is_valid(self):
        message = {"content": None, "tool_calls": [{"function": {"name": "geocode", "arguments": "{}"}}]}
        with patch.object(config, "ZHIPU_API_KEY", "mock"), patch.object(llm.http_clients, "post") as post:
            post.return_value = Mock(status_code=200, json=lambda: {"choices": [{"message": message}]})
            self.assertEqual(llm.chat([])[0], message)


if __name__ == "__main__":
    unittest.main()
