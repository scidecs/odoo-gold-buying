# -*- coding: utf-8 -*-
from odoo.tests import tagged

from .common import GoldCommon


@tagged("post_install", "-at_install")
class TestDemo(GoldCommon):

    def test_example_data_loads(self):
        """The example data runs the real steps, so it must load on every version, and its money must add up."""
        self.env["account.account"].search([("code", "=like", "GOLD%")]).write({"name": "Old"})
        for number, account in enumerate((self.stock_account, self.cost_account, self.loan_account, self.interest_account)):
            account.code = "OLD%s" % number
        self.env["gold.board"]._load_demo()
        sale = self.env["gold.sale"].search([("company_id", "=", self.company.id), ("state", "=", "done")])
        self.assertEqual(len(sale), 1)
        items = sale.line_ids.bar_id.lot_id.item_ids
        self.assertEqual(len(items), 6)
        lots = items.lot_id
        self.assertAlmostEqual(sum(items.mapped("profit")), sale.amount - sale.cost - sum(lots.mapped("cost")) - sum(items.mapped("price")), 1)
        for item in items:
            self.assertAlmostEqual(item.profit, item.part_margin + item.part_purity + item.part_rate + item.part_cost, 2)
        self.assertTrue(self.env["gold.loan"].search_count([("company_id", "=", self.company.id), ("state", "=", "open")]))
