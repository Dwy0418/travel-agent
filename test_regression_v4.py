"""针对本轮发现的自然语言与预约回归风险。"""

import unittest

from travel_agent import changes_ui, revisions


class V4Regression(unittest.TestCase):
    def test_negated_commands_do_not_execute(self):
        for text in ("先不要确认采用", "不要撤销", "别修改行程"):
            self.assertTrue(changes_ui._negated_action(text), text)
        self.assertFalse(changes_ui._negated_action("确认采用"))
        self.assertFalse(changes_ui._negated_action("撤销刚才那一步"))

    def test_overlap_detected_before_booking_is_saved(self):
        day = {"day": 1, "items": [
            {"name": "故宫", "type": "attraction", "start": "09:00", "end": "11:30"},
            {"name": "午餐", "type": "food", "start": "12:00", "end": "13:00"},
            {"name": "景山", "type": "attraction", "start": "13:30", "end": "15:30"},
        ]}
        day["items"][2].update(start="12:30", end="13:00", reserved="12:30-13:00", locked=True)
        errors, _ = revisions.check_day(day, {})
        self.assertTrue(any("重叠" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
