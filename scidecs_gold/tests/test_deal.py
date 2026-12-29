# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import PIC, GoldCommon


@tagged("post_install", "-at_install")
class TestDeal(GoldCommon):

    def test_price_and_bill(self):
        deal = self._deal([(10, 90), (5.5, 80)])
        self.assertAlmostEqual(deal.fine, 9 + 4.4, 4)
        self.assertAlmostEqual(deal.purity, 13.4 / 15.5 * 100, 2)
        self.assertAlmostEqual(deal.total, 13.4 * 10000 * 0.95, 2)
        self.assertAlmostEqual(deal.real_margin, 5, 2)
        self.assertEqual(deal.bill_id.state, "posted")
        self.assertAlmostEqual(deal.bill_id.amount_total, deal.total, 2)
        self.assertAlmostEqual(self._balance(self.stock_account), deal.total, 2)
        self.assertEqual(set(deal.item_ids.mapped("state")), {"held"})
        self.assertEqual(len(set(deal.item_ids.mapped("name"))), 2)

    def test_stones_are_taken_off(self):
        deal = self._deal([], buy=False)
        item = self._item(12, 91.6, deal, stone=1.5, other_less=0.5)
        self.assertAlmostEqual(item.net, 10, 3)
        self.assertAlmostEqual(item.fine, 9.16, 4)
        with self.assertRaises(ValidationError):
            item.stone = 20

    def test_fee_and_bargaining_add_up(self):
        deal = self._deal([(3.333, 91.6), (7.77, 75), (1.111, 58.5)], buy=False, fee_percent=3, adjust=137)
        deal.action_offer()
        self.assertAlmostEqual(deal.total, sum(deal.item_ids.mapped("price")), 2)
        self.assertAlmostEqual(deal.total, self.env.company.currency_id.round(deal.base_total * 0.97 + 137), 2)
        deal.action_buy()
        self.assertAlmostEqual(deal.bill_id.amount_total, deal.total, 2)

    def test_kyc_first(self):
        new = self._customer("New One", "9111111111", "111122223333", kyc=False)
        deal = self._deal(customer=new, buy=False)
        with self.assertRaises(UserError):
            deal.action_offer()
        new.action_kyc_done()
        deal.action_offer()
        new.name = "Another Name"
        self.assertEqual(new.kyc_state, "open")
        with self.assertRaises(UserError):
            deal.action_buy()

    def test_minor_and_blocked(self):
        child = self._customer("Young", "9222222222", "222233334444", kyc=False, birthday=fields.Date.today() - timedelta(days=17 * 365))
        with self.assertRaises(UserError):
            child.action_kyc_done()
        self.seller.blocked_reason = "Stolen gold"
        self.seller.with_user(self.boss).action_block()
        with self.assertRaises(UserError):
            self._deal()

    def test_same_details_need_a_manager(self):
        twin = self._customer("Seller Two", "+91 90000 12345", "999988887777")
        self.assertIn("Seller One", twin.twin_note)
        deal = self._deal(customer=twin, buy=False)
        deal.action_offer()
        self.assertEqual(deal.state, "approval")

    def test_photo_and_test_needed(self):
        deal = self._deal(buy=False)
        deal.item_ids.image = False
        with self.assertRaises(UserError):
            deal.action_offer()
        deal.item_ids.image = PIC
        deal.item_ids.test_ids.unlink()
        with self.assertRaises(UserError):
            deal.action_offer()

    def test_different_readings_need_two_people(self):
        deal = self._deal([], buy=False)
        item = self._item(10, 0, deal, tests=[(91.6, self.tester), (88, self.tester)])
        self.assertAlmostEqual(item.test_gap, 3.6, 2)
        self.assertAlmostEqual(item.purity, 88, 2)
        with self.assertRaises(UserError):
            deal.action_offer()
        self.env["gold.test"].create({"item_id": item.id, "purity": 89, "user_id": self.second.id, "final": True})
        deal.action_offer()
        self.assertAlmostEqual(item.purity, 89, 2)

    def test_approval(self):
        self.branch.approve_above = 50000
        deal = self._deal(buy=False)
        deal.with_user(self.tester).action_offer()
        self.assertEqual(deal.state, "approval")
        with self.assertRaises(UserError):
            deal.with_user(self.tester).action_approve()
        deal.with_user(self.boss).action_approve()
        self.assertEqual(deal.approved_id, self.boss)
        deal.with_user(self.tester).action_buy()
        self.assertEqual(deal.state, "bought")

    def test_low_margin_needs_approval(self):
        self.branch.min_margin = 2
        deal = self._deal(buy=False, adjust=4000)
        deal.action_offer()
        self.assertEqual(deal.state, "approval")
        self.assertIn("margin", deal.approve_note)

    def test_offer_runs_out(self):
        deal = self._deal(buy=False)
        deal.action_offer()
        deal.offer_until = fields.Datetime.now() - timedelta(minutes=1)
        with self.assertRaises(UserError):
            deal.action_buy()
        self.env["gold.rate"].create({"price": 11000, "company_id": self.company.id})
        deal.action_back()
        deal.action_offer()
        self.assertAlmostEqual(deal.total, 94050, 2)

    def test_offer_can_not_be_changed(self):
        deal = self._deal(buy=False)
        deal.action_offer()
        for change in ({"gross": 11}, {"purity": 95}):
            with self.assertRaises(UserError):
                deal.item_ids.write(change)
        with self.assertRaises(UserError):
            deal.item_ids.test_ids.purity = 95
        with self.assertRaises(UserError):
            deal.adjust = 5

    def test_declaration_and_family(self):
        deal = self._deal(buy=False, declared=False)
        deal.action_offer()
        with self.assertRaises(UserError):
            deal.action_buy()
        other = self._deal(buy=False, owner="family")
        with self.assertRaises(UserError):
            other.action_offer()
        other.write({"owner_name": "Spouse", "consent": PIC})
        other.action_offer()

    def test_cash_limit_over_all_deals(self):
        one, two = self._deal([(1, 90)]), self._deal([(1, 90)])
        self.assertAlmostEqual(one.total, 8550, 2)
        self._pay(one.action_pay(), journal=self.cash, reference=False)
        with self.assertRaises(UserError):
            self._pay(two.action_pay(), journal=self.cash, reference=False)
        self._pay(two.action_pay(), amount=1450, journal=self.cash, reference=False)
        with self.assertRaises(UserError):
            self._pay(two.action_pay(), reference=False)
        self._pay(two.action_pay())
        self.assertAlmostEqual(two.due, 0, 2)
        self.assertIn(two.bill_id.payment_state, ("paid", "in_payment"))

    def test_not_more_than_owed(self):
        deal = self._deal()
        with self.assertRaises(UserError):
            self._pay(deal.action_pay(), amount=85501)

    def _release(self, amount=60000, items=((10, 90),)):
        deal = self.env["gold.deal"].create({"customer_id": self.seller.id, "branch_id": self.branch.id, "kind": "release", "lender": "Some Lender",
                                             "pledge_ref": "P1", "release_amount": amount, "release_terms": True, "declared": True, "appraiser_id": self.tester.id})
        with self.assertRaises(UserError):
            deal.action_offer()
        self._pay(deal.action_pay_lender())
        self.assertTrue(deal.released)
        for gross, purity in items:
            self._item(gross, purity, deal)
        return deal

    def test_release_and_sell(self):
        deal = self._release()
        deal.action_offer()
        deal.action_buy()
        self.assertAlmostEqual(deal.due, 25500, 2)
        self._pay(deal.action_pay())
        self.assertIn(deal.bill_id.payment_state, ("paid", "in_payment"))

    def test_release_worth_less(self):
        deal = self._release(amount=90000)
        deal.action_offer()
        deal.action_buy()
        self.assertAlmostEqual(deal.due, -4500, 2)
        self._pay(deal.action_pay())
        self.assertAlmostEqual(deal.due, 0, 2)

    def test_release_but_not_sold(self):
        deal = self._release()
        deal.lost_reason = "Changed their mind"
        with self.assertRaises(UserError):
            deal.action_lost()
        deal.action_release_charge()
        self.assertAlmostEqual(deal.release_charge, 3000, 2)
        with self.assertRaises(UserError):
            deal.action_lost()
        self._pay(deal.action_pay())
        self.assertAlmostEqual(deal.due, 0, 2)
        deal.action_lost()
        self.assertEqual(deal.item_ids.state, "returned")
        self.assertAlmostEqual(self._balance(self.interest_account), -3000, 2)
        partner = deal.customer_id.partner_id
        payable = self.env["account.move.line"].search([("partner_id", "=", partner.id), ("account_id.account_type", "=", "liability_payable")])
        self.assertAlmostEqual(sum(payable.mapped("balance")), 0, 2)

    def test_lost_and_keep_some(self):
        deal = self._deal([(10, 90), (2, 90)], buy=False)
        deal.item_ids[0].action_give_back()
        deal.action_offer()
        deal.action_buy()
        self.assertEqual(sorted(deal.item_ids.mapped("state")), ["held", "returned"])
        self.assertAlmostEqual(deal.total, sum(i.price for i in deal.item_ids if i.state == "held"), 2)
        lost = self._deal(buy=False)
        with self.assertRaises(UserError):
            lost.action_lost()
        lost.lost_reason = "Price"
        lost.action_lost()
        self.assertEqual(lost.item_ids.state, "returned")

    def test_reverse(self):
        deal = self._deal()
        self._pay(deal.action_pay())
        with self.assertRaises(UserError):
            deal.action_reverse()
        self._pay(deal.action_pay())
        deal.action_reverse()
        self.assertEqual(deal.state, "reversed")
        self.assertAlmostEqual(self._balance(self.stock_account), 0, 2)

    def test_claim_stops_everything(self):
        deal = self._deal()
        deal.claim_ref = "CR 12"
        deal.action_claim()
        with self.assertRaises(UserError):
            self._lot(deal.item_ids, [(10, 90)])
        with self.assertRaises(UserError):
            self._sale(items=deal.item_ids)
        deal.action_claim_end()
        lot = self._lot(deal.item_ids, [(9.9, 90)])
        self._sale(bars=lot.bar_ids)
        self.assertIn("Bulk Buyer", deal.path_html)
        self.assertIn(lot.name, deal.path_html)

    def test_second_sale_without_paper_needs_a_manager(self):
        self._deal()
        again = self._deal(buy=False)
        again.action_offer()
        self.assertEqual(again.state, "approval")
        with_bill = self._deal(buy=False, proof="bill", proof_file=PIC)
        with_bill.action_offer()
        self.assertEqual(with_bill.state, "offer")

    def test_lead_to_deal(self):
        lead = self.env["gold.lead"].create({"name": "Caller", "phone": "90000 12345", "branch_id": self.branch.id, "grams": 10, "purity": 90,
                                             "company_id": self.company.id})
        self.assertAlmostEqual(lead.guide_price, 85500, 2)
        self.assertIn("919000012345", lead.whatsapp_url)
        action = lead.action_arrived()
        self.assertEqual(lead.customer_id, self.seller)
        self.assertEqual(action["res_id"], lead.deal_id.id)
        lead.write({"state": "new", "home_visit": True, "visit_at": fields.Datetime.now()})
        with self.assertRaises(UserError):
            lead.action_visit()
