"""Background guide fetching: slow I/O must not block the UI or duplicate jobs."""
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from travel_agent import digest


class DigestBackgroundTests(TestCase):
    def test_returns_immediately_and_deduplicates_city_aliases(self):
        entered, release = Event(), Event()
        payload = {"status": "ok", "items": [{"title": "模拟笔记"}]}

        def slow(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(3))
            return payload

        with patch.object(digest, "fetch_digest", side_effect=slow) as fetch:
            try:
                first = digest.start_fetch("测试城市")
                self.assertTrue(entered.wait(1))
                self.assertFalse(first.done())
                self.assertIs(digest.start_fetch("测试城"), first)
                self.assertEqual(fetch.call_count, 1)
            finally:
                release.set()
            self.assertEqual(first.result(timeout=3), payload)

    def test_worker_failure_returns_recoverable_result(self):
        with patch.object(digest, "fetch_digest", side_effect=RuntimeError("模拟网络异常")), \
                patch.object(digest, "peek_cache", return_value=None):
            result = digest.start_fetch("异常城").result(timeout=3)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["items"], [])

    def test_unwritable_cache_does_not_leave_loading_forever(self):
        with patch.object(digest, "fetch_digest", side_effect=PermissionError("cache")), \
                patch.object(digest, "peek_cache", side_effect=PermissionError("cache")):
            result = digest.start_fetch("只读缓存城").result(timeout=3)
        self.assertEqual(result["status"], "error")

    def test_concurrent_city_cap_does_not_start_unbounded_requests(self):
        release = Event()
        jobs = []
        def slow(*args, **kwargs):
            release.wait(3)
            return {"status": "empty", "items": []}
        with patch.object(digest, "fetch_digest", side_effect=slow) as fetch, \
                patch.object(digest, "peek_cache", return_value=None):
            try:
                jobs = [digest.start_fetch(city) for city in ("限流城甲", "限流城乙")]
                third = digest.start_fetch("限流城丙")
                self.assertTrue(third.done())
                self.assertEqual(third.result()["status"], "error")
            finally:
                release.set()
                for job in jobs:
                    job.result(timeout=3)
            self.assertEqual(fetch.call_count, 2)
