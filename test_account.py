"""账号与评价权限：注册 / 登录 / 退出 / 游客拦截 离线回归。"""

import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import app

ROOT = Path(__file__).parent


class AccountTest(TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = self.tmp / "accounts.json"
        self._patch = patch.object(app, "ACCOUNTS_PATH", self.p)
        self._patch.start()
        app.st.session_state.clear()

    def tearDown(self):
        self._patch.stop()
        app.st.session_state.clear()

    def test_signup_login_logout(self):
        ok, msg = app._do_signup("tester", "tour-pass-1", "测试")
        self.assertTrue(ok, msg)
        self.assertTrue(app._is_logged_in())
        self.assertEqual(app._me_nick(), "测试")

        app._do_logout()
        self.assertFalse(app._is_logged_in())

        ok, _ = app._do_login("tester", "tour-pass-1")
        self.assertTrue(ok)
        self.assertTrue(app._is_logged_in())

        ok2, _ = app._do_login("tester", "wrong")
        self.assertFalse(ok2)

    def test_duplicate_username_rejected(self):
        app._do_signup("tester", "tour-pass-1", "测试")
        app._do_logout()
        ok, _ = app._do_signup("tester", "new-pass-1", "重复")
        self.assertFalse(ok)

    def test_short_password_is_rejected(self):
        ok, msg = app._do_signup("tester", "1234", "测试")
        self.assertFalse(ok)
        self.assertIn("8", msg)

    def test_guest_require_login_blocks(self):
        app._do_logout()
        self.assertFalse(app._is_logged_in())
        self.assertFalse(app._require_login("点赞"))
        # 被拦时弹出登录框
        self.assertTrue(app.st.session_state.get("_login_open"))

    def test_logged_in_identity_is_stable(self):
        app._do_signup("u1", "tour-pass-1", "甲")
        self.assertTrue(app._me_id().startswith("u:"))

    def test_logged_in_like_and_guest_block(self):
        social = self.tmp / "social.json"
        with patch.object(app, "SOCIAL_PATH", social):
            app._do_signup("u1", "tour-pass-1", "甲")
            app._toggle_like("北京市-0")
            self.assertIn("u:u1", app._social_of("北京市-0")["likes"])
            app._do_logout()
            self.assertFalse(app._require_login("点赞"))
            self.assertTrue(app.st.session_state.get("_login_open"))
