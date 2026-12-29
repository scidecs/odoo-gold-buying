# -*- coding: utf-8 -*-
from odoo.tests import Form, tagged

from .common import PIC, GoldCommon

REPORTS = ("purchase", "release", "claim", "loan", "lot", "packet", "label")


@tagged("post_install", "-at_install")
class TestScreens(GoldCommon):

    def test_every_view_opens(self):
        views = self.env["ir.ui.view"].search([("model", "=like", "gold.%"), ("inherit_id", "=", False)])
        self.assertGreater(len(views), 40)
        for user in (self.desk, self.boss):
            for view in views:
                model = self.env[view.model].with_user(user)
                if model.has_access("read") if hasattr(model, "has_access") else model.check_access_rights("read", False):
                    self.env[view.model].with_user(user).get_view(view.id, view.type)

    def test_actions_and_menus(self):
        for action in self.env["ir.actions.act_window"].search([("res_model", "=like", "gold.%")]):
            for kind in action.view_mode.split(","):
                self.env[action.res_model].get_view(False, kind)

    def test_forms_as_people_use_them(self):
        with Form(self.env["gold.customer"].with_user(self.desk)) as form:
            form.name = "Form Customer"
            form.phone = "9333333333"
            form.id_number = "444455556666"
        with Form(self.env["gold.deal"].with_user(self.tester)) as form:
            form.customer_id = self.seller
        deal = form.record if hasattr(form, "record") else form.save()
        with Form(self.env["gold.item"].with_user(self.tester).with_context(default_deal_id=deal.id)) as form:
            form.kind_id = self.chain
            form.gross = 10
            with form.test_ids.new() as test:
                test.purity = 90
            self.assertAlmostEqual(form.fine, 9, 3)
        with Form(self.env["gold.loan"].with_user(self.tester)) as form:
            form.customer_id = self.seller
            form.amount = 100
        with Form(self.env["gold.lead"].with_user(self.desk)) as form:
            form.name = "Caller"
            form.phone = "123"
        with Form(self.env["gold.sale"].with_user(self.boss)) as form:
            form.partner_id = self.buyer
        with Form(self.env["gold.branch"].with_user(self.boss)) as form:
            form.name = "New Branch"

    def test_barcode_is_a_picture(self):
        item = self._deal().item_ids
        self.assertTrue(str(item._barcode()).startswith("data:image/"))
        html = self.env["ir.actions.report"]._render_qweb_html("scidecs_gold.label_document", item.ids)[0].decode()
        self.assertIn("data:image/", html)
        self.assertNotIn("/report/barcode/", html)

    def test_papers(self):
        deal = self._deal([(10, 90), (3, 75)], signature=PIC)
        deal.write({"claim_ref": "CR 1", "lender": "L", "pledge_ref": "P"})
        self._pay(deal.action_pay())
        lot = self._lot(deal.item_ids, [(12.9, 86)])
        self._sale(bars=lot.bar_ids)
        head = self.env["gold.branch"].create({"name": "HO", "company_id": self.company.id})
        packet = self.env["gold.transfer"].create({"branch_id": self.branch.id, "to_id": head.id, "company_id": self.company.id, "seal": "S9"})
        loan = self.env["gold.loan"].create({"customer_id": self.seller.id, "branch_id": self.branch.id, "amount": 1000})
        self._item(5, 90, loan)
        records = {"gold.deal": deal, "gold.loan": loan, "gold.lot": lot, "gold.transfer": packet, "gold.item": deal.item_ids}
        for name in REPORTS:
            report = self.env.ref("scidecs_gold.report_" + name)
            html = self.env["ir.actions.report"].with_user(self.keeper)._render_qweb_html(report.report_name, records[report.model].ids)[0].decode()
            self.assertIn(records[report.model][0].name, html)
        self.assertNotIn("margin", self.env["ir.actions.report"]._render_qweb_html("scidecs_gold.purchase_document", deal.ids)[0].decode().lower().split("<main")[-1]
                         .replace("margin-", ""))
