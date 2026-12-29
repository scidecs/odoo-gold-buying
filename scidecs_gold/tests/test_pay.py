# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import GoldCommon


@tagged("post_install", "-at_install")
class TestIncentive(GoldCommon):

    def _rule(self, **vals):
        return self.env["gold.incentive.rule"].create(dict({"name": "Rule", "value": 10, "company_id": self.company.id}, **vals))

    def _mine(self, user=None):
        return self.env["gold.incentive"].search([("user_id", "=", (user or self.tester).id)])

    def test_when_bought(self):
        self._rule(when="buy", basis="gram", value=20)
        self._rule(when="buy", basis="deal", value=500)
        self._rule(when="buy", basis="amount", value=1, who="person", user_id=self.boss.id)
        self._deal([(10, 90), (10, 80)])
        self.assertAlmostEqual(sum(self._mine().mapped("amount")), 17 * 20 + 500, 2)
        self.assertAlmostEqual(sum(self._mine(self.boss).mapped("amount")), 1615, 2)

    def test_deal_bonus_is_split_exactly(self):
        self._rule(when="buy", basis="deal", value=500)
        self._deal([(1, 90), (1, 90), (1, 90)])
        self.assertEqual(sorted(round(a, 2) for a in self._mine().mapped("amount")), [166.66, 166.67, 166.67])

    def test_when_sold(self):
        self._rule(basis="profit", value=10)
        self._rule(basis="gram", value=20, min_recovery=99.5)
        deal = self._deal()
        self.assertFalse(self._mine())
        lot = self._lot(deal.item_ids, [(9.9, 90)])
        self._sale(bars=lot.bar_ids)
        lines = self._mine()
        self.assertEqual(len(lines), 2)
        self.assertAlmostEqual(deal.profit, 3600, 2)
        self.assertAlmostEqual(sum(lines.mapped("amount")), 360, 2)
        self.assertEqual(len(lines.filtered("note")), 1)

    def test_loss_earns_nothing(self):
        self._rule(basis="profit", value=10)
        deal = self._deal()
        self._sale(items=deal.item_ids, rate=9000)
        self.assertLess(deal.profit, 0)
        self.assertAlmostEqual(self._mine().amount, 0, 2)

    def test_statement(self):
        self._rule(when="buy", basis="gram", value=20)
        self.env["gold.target"].create([{"user_id": self.tester.id, "grams": g, "bonus": b, "company_id": self.company.id} for g, b in ((5, 100), (9, 300), (50, 900))])
        self._deal()
        statement = self.env["gold.statement"].create({"user_id": self.tester.id, "company_id": self.company.id})
        statement.action_fill()
        statement.action_fill()
        self.assertAlmostEqual(statement.total, 180 + 300, 2)
        statement.action_confirm()
        with self.assertRaises(ValidationError):
            self.env["gold.statement"].create({"user_id": self.tester.id, "company_id": self.company.id})

    def test_reversed_purchase_earns_nothing(self):
        self._rule(when="buy", basis="gram", value=20)
        self._deal().action_reverse()
        self.assertFalse(self._mine())
