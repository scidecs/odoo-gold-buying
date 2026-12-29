# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PIC, GoldCommon


@tagged("post_install", "-at_install")
class TestLoan(GoldCommon):

    def _loan(self, amount=60000, items=((10, 90),), give=True, **vals):
        """9 g fine at 10,000 is worth 90,000. Up to 85% may be lent."""
        loan = self.env["gold.loan"].create(dict({"customer_id": self.seller.id, "branch_id": self.branch.id, "amount": amount, "declared": True,
                                                  "appraiser_id": self.tester.id, "interest_rate": 1}, **vals))
        for gross, purity in items:
            self._item(gross, purity, loan)
        if give:
            self._pay(loan.action_lend())
        return loan

    def test_limit(self):
        loan = self._loan(amount=76501, give=False)
        loan.action_value()
        self.assertAlmostEqual(loan.value, 90000, 2)
        self.assertAlmostEqual(loan.limit_amount, 76500, 2)
        with self.assertRaises(UserError):
            loan.action_lend()
        loan.amount = 76500
        self._pay(loan.action_lend())
        self.assertEqual(loan.state, "open")
        self.assertEqual(loan.item_ids.state, "pledged")
        self.assertAlmostEqual(self._balance(self.loan_account), 76500, 2)

    def test_limit_steps(self):
        """40 g fine is worth 400,000: 80% is 320,000, more than the 250,000 that 85% may reach."""
        loan = self._loan(amount=320000, items=((40, 100),), give=False)
        loan.action_value()
        self.assertAlmostEqual(loan.limit_percent, 80, 2)
        self.assertAlmostEqual(loan.limit_amount, 320000, 2)

    def test_bullet_counts_the_interest(self):
        loan = self._loan(amount=70000, give=False, scheme="bullet", months=12)
        loan.action_value()
        self.assertAlmostEqual(loan.limit_amount, 76500 / 1.12, 1)
        with self.assertRaises(UserError):
            self._pay(loan.action_lend(), user=self.tester)

    def test_price_is_the_lower_one(self):
        now = fields.Datetime.now()
        for days, price in ((1, 9800), (2, 9000)):
            self.env["gold.rate"].create({"price": price, "closing": True, "company_id": self.company.id, "at": now - timedelta(days=days)})
        self.assertAlmostEqual(self.env["gold.rate"]._pledge_price("gold", self.company), 9400, 2)

    def test_bars_and_weight(self):
        with self.assertRaises(UserError):
            loan = self._loan(give=False, items=())
            self._item(10, 99.9, loan, kind=self.barkind)
            loan.action_lend()
        with self.assertRaises(UserError):
            loan = self._loan(give=False, items=())
            self._item(51, 99.9, loan, kind=self.coin)
            loan.action_lend()

    def test_interest_first(self):
        """60,000 at 1% a month for 73 days: 60,000 x 12% x 73 / 365 = 1,440."""
        loan = self._loan()
        self._days_ago(loan, 73, "counted_to", "date", "due_date")
        self.assertAlmostEqual(loan.interest_now, 1440, 2)
        self._pay(loan.action_receive(), amount=11440)
        self.assertAlmostEqual(loan.principal, 50000, 2)
        self.assertAlmostEqual(loan.interest_now, 0, 2)
        self.assertAlmostEqual(self._balance(self.interest_account), -1440, 2)
        self.assertAlmostEqual(self._balance(self.loan_account), 50000, 2)
        with self.assertRaises(UserError):
            self._pay(loan.action_receive(), amount=50001)
        self._pay(loan.action_receive())
        self.assertEqual(loan.state, "closed")
        self.assertTrue(loan.return_by)
        self.assertAlmostEqual(self._balance(self.loan_account), 0, 2)

    def test_release(self):
        loan = self._loan()
        with self.assertRaises(UserError):
            loan.action_release()
        self._pay(loan.action_receive())
        with self.assertRaises(UserError):
            loan.action_release()
        loan.write({"return_ok": True, "collector": "Heir"})
        with self.assertRaises(UserError):
            loan.action_release()
        loan.collector_proof = PIC
        loan.action_release()
        self.assertEqual(loan.item_ids.state, "released")

    def test_renew_and_add(self):
        loan = self._loan()
        self._days_ago(loan, 73, "counted_to", "date", "due_date")
        with self.assertRaises(UserError):
            loan.action_renew()
        self._pay(loan.action_receive(), amount=1440)
        due = loan.due_date
        loan.action_renew()
        self.assertGreater(loan.due_date, due)
        self.assertEqual(loan.renewals, 1)
        self.assertAlmostEqual(loan._room(), 16500, 2)
        with self.assertRaises(UserError):
            self._pay(loan.action_topup(), amount=16501)
        self._pay(loan.action_topup(), amount=16500)
        self.assertAlmostEqual(loan.principal, 76500, 2)

    def test_pledged_gold_stays(self):
        loan = self._loan()
        with self.assertRaises(UserError):
            self._lot(loan.item_ids, [(10, 90)])
        with self.assertRaises(UserError):
            loan.amount = 1

    def test_auction(self):
        """Owed 61,440. Sold for 85,000 with 1,000 of costs: 22,560 goes back to the customer."""
        loan = self._loan()
        with self.assertRaises(UserError):
            loan.action_notice()
        self._days_ago(loan, 73, "counted_to", "date")
        self._days_ago(loan, 300, "due_date")
        self.assertEqual(loan.risk, "late")
        loan.with_user(self.boss).action_notice()
        loan.write({"auction_buyer_id": self.buyer.id, "auction_amount": 80000, "auction_cost": 1000})
        with self.assertRaises(UserError):
            loan.action_auction()
        self._days_ago(loan, 14, "auction_from")
        with self.assertRaises(UserError):
            loan.action_auction()  # below 90% of 90,000
        loan.auction_amount = 85000
        self._pay(loan.action_auction())
        self.assertEqual(loan.state, "auctioned")
        self.assertAlmostEqual(loan.surplus, 22560, 2)
        self._pay(loan.action_surplus())
        self.assertAlmostEqual(loan.surplus, 0, 2)
        self.assertAlmostEqual(self._balance(self.loan_account), 0, 2)
        self.assertEqual(loan.item_ids.state, "auctioned")

    def test_reserve_after_two_failures(self):
        loan = self._loan()
        loan.sudo().write({"state": "notice"})
        self.assertAlmostEqual(loan.reserve, 81000, 2)
        loan.action_auction_failed()
        loan.action_auction_failed()
        loan.invalidate_recordset()
        self.assertAlmostEqual(loan.reserve, 76500, 2)

    def test_refused(self):
        loan = self._loan(give=False)
        loan.action_refuse()
        self.assertEqual(loan.item_ids.state, "returned")
