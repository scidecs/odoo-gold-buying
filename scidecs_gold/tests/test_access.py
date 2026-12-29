# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import GoldCommon


@tagged("post_install", "-at_install")
class TestAccess(GoldCommon):

    def test_whole_day_with_real_roles(self):
        """Each person does their own part, without help from an administrator."""
        deal = self.env["gold.deal"].with_user(self.desk).create({"customer_id": self.seller.id, "branch_id": self.branch.id, "appraiser_id": self.tester.id,
                                                                  "declared": True})
        self.env.flush_all()
        item = self._item(10, 90, deal)
        with self.assertRaises(AccessError):
            item.with_user(self.desk).gross = 12
        item.with_user(self.tester).gross = 11
        item.with_user(self.tester).gross = 10
        deal.with_user(self.tester).action_offer()
        deal.with_user(self.tester).action_buy()
        self.assertAlmostEqual(deal.total, 85500, 2)
        self._pay(deal.with_user(self.desk).action_pay(), user=self.desk)
        lot = self.env["gold.lot"].with_user(self.keeper).create({"branch_id": self.branch.id, "witness_id": self.second.id})
        lot.action_fill()
        lot.weight_in = 10
        lot.action_melt()
        bar = self.env["gold.bar"].with_user(self.keeper).create({"lot_id": lot.id, "weight": 10})
        lot.action_melted()
        self.env["gold.test"].with_user(self.keeper).create({"bar_id": bar.id, "method": "fire", "purity": 90})
        lot.action_done()
        sale = self.env["gold.sale"].with_user(self.boss).create({"partner_id": self.buyer.id, "branch_id": self.branch.id, "rate": 10000,
                                                                  "tax_ids": [(6, 0, [])], "line_ids": [(0, 0, {"bar_id": bar.id})]})
        sale.action_agree()
        sale.action_done()
        self._pay(sale.action_pay(), user=self.boss)
        self.assertAlmostEqual(deal.with_user(self.boss).profit, 4500, 2)

    def test_margin_and_profit_are_hidden(self):
        deal = self._deal()
        for user in (self.desk, self.tester, self.keeper):
            with self.assertRaises(AccessError):
                deal.with_user(user).read(["profit"])
            with self.assertRaises(AccessError):
                deal.item_ids.with_user(user).read(["margin"])
            with self.assertRaises(AccessError):
                self.env["gold.band"].with_user(user).search([]).read(["margin"])
            with self.assertRaises(AccessError):
                self.env["gold.sale"].with_user(user).search([])

    def test_only_managers(self):
        deal = self._deal()
        deal.claim_ref = "X"
        for name in ("action_claim", "action_reverse"):
            with self.assertRaises(UserError):
                getattr(deal.with_user(self.keeper), name)()
        with self.assertRaises(UserError):
            self.seller.with_user(self.desk).action_block()
        with self.assertRaises(AccessError):
            self.env["gold.rate"].with_user(self.tester).create({"price": 1})

    def test_history_can_not_be_changed(self):
        log = self._deal().item_ids.log_ids[:1]
        for change in (lambda: log.with_user(self.boss).write({"note": "x"}), lambda: log.with_user(self.boss).unlink()):
            with self.assertRaises(AccessError):
                change()

    def test_own_incentives(self):
        self.env["gold.incentive.rule"].create({"name": "R", "value": 10, "when": "buy", "company_id": self.company.id})
        self._deal()
        self.assertTrue(self.env["gold.incentive"].with_user(self.tester).search([]))
        self.assertFalse(self.env["gold.incentive"].with_user(self.second).search([]))
        self.assertTrue(self.env["gold.incentive"].with_user(self.boss).search([]))

    def test_other_company(self):
        other = self.env["res.company"].create({"name": "Other Gold"})
        self.env["gold.branch"]._set_up_companies()
        far = self.env["gold.branch"].search([("company_id", "=", other.id)])
        self.assertTrue(far)
        self.assertFalse(self.env["gold.branch"].with_user(self.boss).search([("company_id", "=", other.id)]))
        with self.assertRaises(AccessError):
            far.with_user(self.boss).read(["cash_limit"])

    def test_board(self):
        self._deal()
        board = self.env["gold.board"].with_user(self.desk).create({})
        self.assertAlmostEqual(board.safe_grams, 10, 3)
        self.assertEqual(board.to_get, 0)
        action = board.with_context(gold_figure="safe_grams").action_show()
        self.assertEqual(action["res_model"], "gold.item")
