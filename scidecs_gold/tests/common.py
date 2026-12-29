# -*- coding: utf-8 -*-
import base64
from datetime import timedelta
from io import BytesIO

from PIL import Image

from odoo import fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import new_test_user

from ..models import compat

_buffer = BytesIO()
Image.new("RGB", (8, 8), "gold").save(_buffer, "PNG")
PIC = base64.b64encode(_buffer.getvalue()).decode()


class GoldCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.env.user.write({"company_ids": [(4, cls.company.id)], "company_id": cls.company.id,
                            compat.OWN_GROUPS_FIELD: [(4, cls.env.ref("scidecs_gold.group_gold_manager").id)]})
        env = cls.env
        env["gold.branch"]._set_up_companies()
        cls.branch = env["gold.branch"].search([("company_id", "=", cls.company.id)], limit=1)
        Account = env["account.account"].with_company(cls.company)

        def account(code, name, kind, **vals):
            return Account.create(dict({"code": code, "name": name, "account_type": kind}, **vals))
        cls.stock_account = account("GOLD1", "Gold in Stock", "asset_current")
        cls.cost_account = account("GOLD2", "Cost of Gold", "expense_direct_cost")
        cls.loan_account = account("GOLD3", "Gold Loans", "asset_receivable", reconcile=True)
        cls.interest_account = account("GOLD4", "Interest", "income_other")
        cls.branch.write({"tz": "Asia/Kolkata", "hold_days": 0, "cash_limit": 10000, "stock_account_id": cls.stock_account.id, "cost_account_id": cls.cost_account.id,
                          "loan_account_id": cls.loan_account.id, "interest_account_id": cls.interest_account.id})
        env["gold.band"].search([("company_id", "=", cls.company.id)]).write({"margin": 5})
        cls.rate = env["gold.rate"].create({"price": 10000, "company_id": cls.company.id, "at": fields.Datetime.now() - timedelta(hours=1)})
        cls.chain, cls.coin, cls.barkind = (env.ref("scidecs_gold.kind_" + k) for k in ("chain", "coin", "bar"))
        cls.boss, cls.boss2 = cls._user("gold_boss", "manager"), cls._user("gold_boss2", "manager")
        cls.tester, cls.second, cls.keeper, cls.desk = (cls._user(l, g) for l, g in (
            ("gold_tester", "appraiser"), ("gold_second", "appraiser"), ("gold_keeper", "vault"), ("gold_desk", "front")))
        cls.seller = cls._customer("Seller One", "9000012345", "123456789012")
        cls.cash, cls.bank = cls.company_data["default_journal_cash"], cls.company_data["default_journal_bank"]
        cls.buyer = env["res.partner"].create({"name": "Bulk Buyer"})

    @classmethod
    def _user(cls, login, group):
        return new_test_user(cls.env, login=login, groups="scidecs_gold.group_gold_" + group, company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])

    @classmethod
    def _customer(cls, name, phone, number, kyc=True, **vals):
        rec = cls.env["gold.customer"].create(dict({
            "name": name, "phone": phone, "id_number": number, "id_front": PIC, "photo": PIC, "birthday": "1980-01-01", "address_ok": True,
            "family_ok": True, "company_id": cls.company.id, "branch_id": cls.branch.id}, **vals))
        if kyc:
            rec.action_kyc_done()
        return rec

    @classmethod
    def _item(cls, gross, purity, owner, stone=0, kind=None, tests=None, **vals):
        return cls.env["gold.item"].create(dict({
            "kind_id": (kind or cls.chain).id, "gross": gross, "stone": stone, "image": PIC, "%s_id" % owner._name.split(".")[1]: owner.id,
            "test_ids": [(0, 0, {"purity": p, "user_id": u.id}) for p, u in (tests or [(purity, cls.tester)])]}, **vals))

    @classmethod
    def _deal(cls, items=((10, 90),), customer=None, buy=True, **vals):
        """Rate 10,000 and margin 5%: 10 g at 90% is 9 g fine, so 85,500."""
        deal = cls.env["gold.deal"].create(dict({"customer_id": (customer or cls.seller).id, "branch_id": cls.branch.id, "appraiser_id": cls.tester.id,
                                                 "declared": True}, **vals))
        for gross, purity in items:
            cls._item(gross, purity, deal)
        if buy:
            deal.action_offer()
            if deal.state == "approval":
                deal.with_user(cls.boss).action_approve()
            deal.action_buy()
        return deal

    @classmethod
    def _pay(cls, action, amount=None, journal=None, reference="UTR1", user=None):
        wizard = cls.env["gold.pay"].browse(action["res_id"])
        wizard.write(dict({"journal_id": (journal or cls.bank).id, "reference": reference}, **({"amount": amount} if amount is not None else {})))
        (wizard.with_user(user) if user else wizard).action_confirm()

    def _lot(self, items, bars, cost=0, bars_in=None, dust=0):
        """bars: [(weight, purity)]"""
        lot = self.env["gold.lot"].create({"branch_id": self.branch.id, "witness_id": self.second.id, "cost": cost, "melter_id": self.keeper.id, "dust": dust})
        items.write({"lot_id": lot.id})
        if bars_in:
            bars_in.write({"into_lot_id": lot.id})
        lot.weight_in = lot.net_in
        lot.action_melt()
        for weight, _purity in bars:
            self.env["gold.bar"].create({"lot_id": lot.id, "weight": weight})
        lot.loss_note = "Dirt"
        lot.action_melted()
        for bar, (_weight, purity) in zip(lot.bar_ids.sorted("id"), bars):
            self.env["gold.test"].create({"bar_id": bar.id, "method": "fire", "purity": purity})
        lot.action_done()
        return lot

    def _sale(self, bars=None, items=None, rate=10000, done=True, **vals):
        sale = self.env["gold.sale"].create(dict({"partner_id": self.buyer.id, "branch_id": self.branch.id, "rate": rate, "tax_ids": [(6, 0, [])],
            "line_ids": [(0, 0, {"bar_id": b.id}) for b in bars or []] + [(0, 0, {"item_id": i.id}) for i in items or []]}, **vals))
        sale.action_agree()
        if done:
            sale.action_done()
        return sale

    def _balance(self, account):
        return sum(self.env["account.move.line"].search([("account_id", "=", account.id), ("parent_state", "=", "posted")]).mapped("balance"))

    def _days_ago(self, record, days, *names):
        """Move dates back, as if the record was made earlier."""
        self.env.flush_all()
        for name in names:
            self.env.cr.execute("UPDATE %s SET %s = %s - %s" % (record._table, name, name, int(days)) + " WHERE id = %s", [record.id])
        self.env.invalidate_all()
