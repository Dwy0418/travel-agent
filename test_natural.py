"""自然语言抽取单测：单字关键词被更长名词误伤（熊猫→宠物、热狗→宠物、娃娃菜→小孩）。"""

from __future__ import annotations

import unittest

from travel_agent import natural


class HardExtraction(unittest.TestCase):
    def test_panda_base_not_pet_friendly(self):
        """「熊猫基地」里的「猫」不能再注入宠物硬需求（E04 曾因此与雨天互斥）。"""
        self.assertEqual(natural.extract_hard("美食 + 熊猫基地"), [])
        self.assertEqual(natural.extract_companions("美食 + 熊猫基地"), [])

    def test_panda_request_keeps_other_dimensions(self):
        parsed = natural.extract_all("美食 + 熊猫基地")
        self.assertIn("美食打卡", parsed["preferences"])
        self.assertNotIn("宠物友好", parsed["hard"])
        self.assertNotIn("携带宠物", parsed["companions"])

    def test_real_pet_still_detected(self):
        self.assertEqual(natural.extract_hard("带宠物"), ["宠物友好"])
        self.assertEqual(natural.extract_companions("带狗"), ["携带宠物"])
        self.assertEqual(natural.extract_hard("我家猫一起去"), ["宠物友好"])

    def test_food_names_with_dog_not_pet(self):
        self.assertEqual(natural.extract_hard("想吃热狗和狗不理包子"), [])
        self.assertEqual(natural.extract_companions("想吃热狗和狗不理包子"), [])

    def test_children_words_not_triggered_by_vegetables(self):
        self.assertEqual(natural.extract_companions("点一份娃娃菜"), [])
        self.assertEqual(natural.extract_companions("带娃"), ["带小孩"])


class OtherDimensions(unittest.TestCase):
    def test_negated_preference_still_ignored(self):
        self.assertNotIn("文化历史", natural.extract_preferences("不想逛古镇"))

    def test_avoid_rules_untouched(self):
        self.assertIn("不爬山", natural.extract_avoid("不爬山，尽量少走路"))


if __name__ == "__main__":
    unittest.main()
