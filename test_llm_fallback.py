import unittest
from unittest.mock import Mock, patch

from travel_agent import config, llm


class LlmRetryTests(unittest.TestCase):
    def test_retries_only_zhipu(self):
        with patch.multiple(config, ZHIPU_API_KEY="z-key", LLM_RETRIES=1), \
             patch.object(llm.time, "sleep"), patch.object(llm.requests, "post") as post:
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
             patch.object(llm.requests, "post") as post:
            with self.assertRaises(llm.LLMError) as err:
                llm.chat([])
        post.assert_not_called()
        self.assertIn("ZHIPU_API_KEY", str(err.exception))


if __name__ == "__main__":
    unittest.main()
