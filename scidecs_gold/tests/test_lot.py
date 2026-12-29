# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import GoldCommon


@tagged("post_install", "-at_install")
class TestLot(GoldCommon):

    def test_whole_cycle_by_hand(self):
        """Two deals, one lot, one bar, sold at a higher rate.

        A: 10 g at 90% = 9 g fine, paid 85,500. B: 10 g at 80% = 8 g fine, paid 76,000. Together 20 g, 17 g fine, 85%.
        Bar: 19.8 g at 85% = 16.83 g fine, recovery 99%. Sold at 10,200: 171,666. Melting costs 1,700.
        A gets 9/17: 90,882 for 8.91 g, less 900 of costs. Profit A = 90,882 - 85,500 - 900 = 4,482.
        """
        a, b = self._deal([(10, 90)]), self._deal([(10, 80)])
        lot = self._lot(a.item_ids | b.item_ids, [(19.8, 85)], cost=1700)
        self.assertAlmostEqual(lot.purity_in, 85, 2)
        self.assertAlmostEqual(lot.loss_percent, 1, 2)
        self.assertAlmostEqual(lot.recovery, 99, 2)
        sale = self._sale(bars=lot.bar_ids, rate=10200)
        self.assertAlmostEqual(sale.amount, 171666, 2)
        item = a.item_ids
        self.assertTrue(item.settled and a.done)
        self.assertAlmostEqual(item.got_fine, 8.91, 4)
        self.assertAlmostEqual(item.sale_amount, 90882, 2)
        self.assertAlmostEqual(item.part_margin, 4500, 2)
        self.assertAlmostEqual(item.part_purity, -900, 2)
        self.assertAlmostEqual(item.part_rate, 1782, 2)
        self.assertAlmostEqual(item.part_cost, -900, 2)
        self.assertAlmostEqual(a.profit, 4482, 2)
        self.assertAlmostEqual(a.profit + b.profit, 171666 - 161500 - 1700, 2)
        self.assertAlmostEqual(self._balance(self.stock_account), 0, 2)
        self.assertAlmostEqual(self._balance(self.cost_account), 161500, 2)

    def test_two_bars_known_only_when_both_are_sold(self):
        deal = self._deal([(20, 90)])
        lot = self._lot(deal.item_ids, [(10, 90), (9.9, 90)])
        one, two = lot.bar_ids.sorted("id")
        self._sale(bars=one)
        self.assertFalse(deal.item_ids.settled)
        self._sale(bars=two, rate=11000)
        self.assertTrue(deal.done)
        self.assertAlmostEqual(deal.profit, 90000 + 98010 - 171000, 2)
        self.assertAlmostEqual(self._balance(self.stock_account), 0, 1)

    def test_bar_melted_again(self):
        """The result goes through two lots and still adds up."""
        a, b = self._deal([(10, 90)]), self._deal([(10, 80)])
        first = self._lot(a.item_ids, [(10, 90)], cost=100)
        second = self._lot(b.item_ids, [(20, 85)], cost=200, bars_in=first.bar_ids)
        self.assertAlmostEqual(second.fine_in, 17, 3)
        self._sale(bars=second.bar_ids)
        self.assertTrue(a.done and b.done)
        self.assertAlmostEqual(a.profit + b.profit, 170000 - 161500 - 300, 1)
        self.assertAlmostEqual(a.profit, 90000 - 85500 - 100 - 200 * 9 / 17, 1)
        self.assertAlmostEqual(self._balance(self.stock_account), 0, 1)
        self.assertIn(second.bar_ids.name, a.path_html)

    def test_buyer_reads_less(self):
        deal = self._deal([(10, 90)])
        lot = self._lot(deal.item_ids, [(10, 90)])
        sale = self._sale(bars=lot.bar_ids, done=False, cost=500)
        sale.line_ids.buyer_purity = 89
        with self.assertRaises(UserError):
            sale.action_done()
        sale.line_ids.referee_purity = 89.5
        sale.accepted = True
        sale.action_done()
        self.assertAlmostEqual(sale.amount, 89500, 2)
        self.assertAlmostEqual(deal.profit, 89500 - 500 - 85500, 2)
        with self.assertRaises(UserError):
            sale.line_ids.buyer_purity = 95

    def test_rate_fixed_later_and_payment(self):
        lot = self._lot(self._deal().item_ids, [(10, 90)])
        sale = self._sale(bars=lot.bar_ids, rate=0, done=False)
        with self.assertRaises(UserError):
            sale.action_done()
        sale.rate = 10000
        sale.action_done()
        self._pay(sale.action_pay(), amount=40000)
        self.assertAlmostEqual(sale.due, 50000, 2)
        with self.assertRaises(UserError):
            self._pay(sale.action_pay(), amount=50001)
        self._pay(sale.action_pay())
        self.assertIn(sale.invoice_id.payment_state, ("paid", "in_payment"))

    def test_tax_is_yours_to_choose(self):
        tax = self.env["account.tax"].create({"name": "T3", "amount": 3, "type_tax_use": "sale", "company_id": self.company.id})
        lot = self._lot(self._deal().item_ids, [(10, 90)])
        sale = self._sale(bars=lot.bar_ids, tax_ids=[(6, 0, tax.ids)])
        self.assertAlmostEqual(sale.total, 92700, 2)

    def test_sold_as_it_is(self):
        deal = self._deal()
        self._sale(items=deal.item_ids, rate=10500)
        self.assertEqual(deal.item_ids.state, "sold")
        self.assertAlmostEqual(deal.profit, 9000, 2)
        self.assertAlmostEqual(self._balance(self.stock_account), 0, 2)

    def test_taken_back(self):
        lot = self._lot(self._deal().item_ids, [(10, 90)])
        sale = self._sale(bars=lot.bar_ids, done=False)
        with self.assertRaises(ValidationError):
            self._sale(bars=lot.bar_ids)
        sale.action_take_back()
        self.assertEqual(lot.bar_ids.state, "ready")
        self._sale(bars=lot.bar_ids)

    def test_keeping_days(self):
        self.branch.hold_days = 3
        deal = self._deal()
        with self.assertRaises(UserError):
            self._lot(deal.item_ids, [(10, 90)])
        self._days_ago(deal.item_ids, 3, "hold_until")
        lot = self.env["gold.lot"].create({"branch_id": self.branch.id})
        lot.action_fill()
        self.assertEqual(lot.item_ids, deal.item_ids)

    def test_doubt_is_melted_alone(self):
        a = self._deal(buy=False)
        a.item_ids.doubt = True
        a.action_offer()
        a.action_buy()
        b = self._deal()
        with self.assertRaises(UserError):
            self._lot(a.item_ids | b.item_ids, [(20, 90)])

    def test_loss_and_weight(self):
        deal = self._deal()
        lot = self.env["gold.lot"].create({"branch_id": self.branch.id, "witness_id": self.second.id, "melter_id": self.keeper.id})
        deal.item_ids.lot_id = lot
        lot.weight_in = 10
        lot.action_melt()
        bar = self.env["gold.bar"].create({"lot_id": lot.id, "weight": 11})
        with self.assertRaises(UserError):
            lot.action_melted()
        bar.weight = 9.5
        with self.assertRaises(UserError):
            lot.action_melted()
        lot.loss_note = "Lac inside"
        lot.action_melted()
        with self.assertRaises(UserError):
            lot.action_done()
        with self.assertRaises(UserError):
            bar.weight = 9.9

    def test_undo(self):
        deal = self._deal()
        lot = self.env["gold.lot"].create({"branch_id": self.branch.id, "witness_id": self.second.id, "melter_id": self.keeper.id})
        deal.item_ids.lot_id = lot
        lot.weight_in = 10
        lot.action_melt()
        lot.action_undo()
        self.assertEqual(deal.item_ids.state, "held")

    def test_packet(self):
        head = self.env["gold.branch"].create({"name": "Head Office", "company_id": self.company.id, "head_office": True})
        deal = self._deal()
        packet = self.env["gold.transfer"].create({"branch_id": self.branch.id, "to_id": head.id, "item_ids": [(6, 0, deal.item_ids.ids)], "seal": "S1",
                                                   "weight_out": 12, "company_id": self.company.id, "packed_id": self.keeper.id})
        with self.assertRaises(UserError):
            packet.action_send()
        packet.witness_id = self.second
        packet.action_send()
        with self.assertRaises(UserError):
            self._lot(deal.item_ids, [(10, 90)])
        packet.weight_in = 11.5
        with self.assertRaises(UserError):
            packet.action_receive()
        packet.gap_note = "Wet paper"
        packet.action_receive()
        self.assertEqual(deal.item_ids.branch_id, head)
        self.assertEqual(deal.item_ids.state, "held")

    def test_safe_count(self):
        self._deal()
        count = self.env["gold.count"].create({"branch_id": self.branch.id, "pieces": 1, "weight": 9, "user_id": self.keeper.id, "witness_id": self.second.id,
                                               "company_id": self.company.id})
        with self.assertRaises(UserError):
            count.action_done()
        count.weight = 10
        count.action_done()
        self.assertAlmostEqual(count.gap, 0, 3)
        with self.assertRaises(UserError):
            count.weight = 11
