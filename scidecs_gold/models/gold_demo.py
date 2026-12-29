# -*- coding: utf-8 -*-
import base64
from datetime import timedelta
from io import BytesIO

from PIL import Image, ImageDraw

from odoo import api, fields, models

from . import compat

GOLD, DARK, PAPER = (212, 165, 55), (150, 108, 24), (246, 243, 236)


def picture(kind):
    """A plain drawing for the example data, so that no photo of a real person or piece is shipped."""
    image = Image.new("RGB", (480, 480), PAPER)
    d = ImageDraw.Draw(image)
    if kind == "Bangle":
        d.ellipse((90, 90, 390, 390), outline=GOLD, width=34)
        d.ellipse((90, 90, 390, 390), outline=DARK, width=4)
    elif kind == "Ring":
        d.ellipse((130, 170, 350, 390), outline=GOLD, width=28)
        d.polygon([(240, 90), (290, 140), (240, 190), (190, 140)], fill=(196, 216, 232), outline=DARK)
    elif kind == "Coin":
        d.ellipse((110, 110, 370, 370), fill=GOLD, outline=DARK, width=8)
        d.ellipse((145, 145, 335, 335), outline=DARK, width=4)
    elif kind == "Earrings":
        for x in (150, 330):
            d.arc((x - 25, 90, x + 25, 150), 180, 360, fill=DARK, width=8)
            d.polygon([(x, 140), (x + 55, 300), (x - 55, 300)], fill=GOLD, outline=DARK)
            d.ellipse((x - 14, 305, x + 14, 333), fill=GOLD, outline=DARK)
    elif kind == "person":
        d.ellipse((165, 90, 315, 240), fill=(150, 160, 175))
        d.pieslice((90, 260, 390, 560), 180, 360, fill=(150, 160, 175))
    elif kind == "paper":
        d.rectangle((60, 120, 420, 360), fill="white", outline=(150, 160, 175), width=4)
        d.rectangle((85, 150, 185, 270), fill=(210, 216, 224))
        for y in (160, 195, 230, 300):
            d.rectangle((210, y, 390, y + 12), fill=(210, 216, 224))
    else:  # a chain
        for i in range(9):
            x, y = 70 + i * 40, 150 + abs(4 - i) * -14 + 90
            d.ellipse((x - 26, y - 18, x + 26, y + 18), outline=GOLD, width=11)
        d.ellipse((205, 290, 275, 360), fill=GOLD, outline=DARK, width=4)
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode()


class GoldDemo(models.TransientModel):
    """Example data, loaded only into databases created with demo data. Every name is invented."""
    _inherit = "gold.board"

    @api.model
    def _load_demo(self):
        env, company = self.env, self.env.company
        bank = env["account.journal"].search([("type", "=", "bank"), ("company_id", "=", company.id)], limit=1)
        if not bank:
            return
        head = env["gold.branch"]._default()
        head.write({"name": "Head Office", "head_office": True, "hold_days": 3, "approve_above": 500000})
        self._demo_accounts(head)
        town = head.copy({"name": "Market Road", "head_office": False, "sequence": 20})
        head.sequence = 30
        now, day = fields.Datetime.now(), head._today()
        for i in range(30, -1, -1):
            price = 12600 + (30 - i) * 14 + (i * 37 % 11 - 5) * 22
            env["gold.rate"].create([{"at": now - timedelta(days=i, hours=1), "price": price, "closing": bool(i), "source": "Example"},
                                     {"at": now - timedelta(days=i, hours=1), "price": price / 80, "metal": "silver", "closing": bool(i), "source": "Example"}])
        users = {}
        for name, group in (("Meera Joshi", "front"), ("Anil Rao", "appraiser"), ("Farah Khan", "appraiser"), ("Sunil Das", "vault")):
            users[name] = env["res.users"].with_context(no_reset_password=True).create({
                "name": name, "login": "gold.%s" % group + ("2" if name.startswith("Farah") else ""), "company_id": company.id,
                "company_ids": [(6, 0, company.ids)], compat.OWN_GROUPS_FIELD: [(6, 0, [env.ref("base.group_user").id, env.ref("scidecs_gold.group_gold_" + group).id])]})
        rules = env["gold.incentive.rule"].create([
            {"name": "Appraiser, per gram", "basis": "gram", "value": 15, "min_recovery": 98.5}, {"name": "Appraiser, share of profit", "basis": "profit", "value": 2},
            {"name": "Enquiry that became a deal", "who": "handler", "basis": "deal", "value": 200, "when": "buy"}])
        env["gold.target"].create([{"user_id": users["Anil Rao"].id, "grams": g, "bonus": b} for g, b in ((50, 1000), (100, 3000))])
        kinds = {k.name: k for k in env["gold.kind"].search([])}
        people = {}
        for i, (name, year) in enumerate((("Lakshmi Iyer", 1974), ("Ravi Shetty", 1988), ("Nazia Begum", 1981), ("Thomas Mathew", 1969), ("Kavya Gowda", 1992),
                                          ("Prakash Hegde", 1979), ("Sunita Verma", 1985))):
            people[name] = env["gold.customer"].create({
                "name": name, "phone": "+91 90000 2000%d" % i, "id_number": "0000 0000 100%d" % i, "id_front": picture("paper"), "photo": picture("person"),
                "birthday": "%d-05-1%d" % (year, i), "address": "Example Street %d" % (i + 1), "address_ok": True, "family_name": "Family Member",
                "family_phone": "+91 90000 3000%d" % i, "family_ok": True, "branch_id": town.id})
        for name in list(people)[:-1]:
            people[name].action_kyc_done()

        def item(owner, kind, gross, stone, purity, user, **vals):
            tests = vals.pop("tests", [purity])
            return env["gold.item"].create(dict({
                "kind_id": kinds[kind].id, "gross": gross, "stone": stone, "image": picture(kind), "%s_id" % owner._name.split(".")[1]: owner.id,
                "test_ids": [(0, 0, {"purity": p, "method": "xrf" if j else "stone", "machine": "XRF 1" if j else False, "user_id": u.id, "final": p == purity})
                             for j, (p, u) in enumerate(zip([purity - 0.4] + tests, [user, user, users["Farah Khan"]]))]}, **vals))

        def deal(name, items, user="Anil Rao", buy=True, pay=True, branch=town, **vals):
            rec = env["gold.deal"].create(dict({"customer_id": people[name].id, "branch_id": branch.id, "appraiser_id": users[user].id, "declared": True,
                                                "proof": "bill", "proof_file": picture("paper"), "proof_name": "bill.png"}, **vals))
            for row in items:
                item(rec, *row, users[user])
            if buy:
                rec.action_offer()
                if rec.state == "approval":
                    rec.action_approve()
                rec.action_buy()
                if pay:
                    self._demo_pay(rec.action_pay(), bank)
            return rec

        def back(rec, days):
            """The example deals were made some days ago."""
            rec.sudo().date_bought = day - timedelta(days=days)
            rec.item_ids.sudo().with_context(gold_system=True).write({"date_bought": day - timedelta(days=days), "hold_until": day - timedelta(days=days - 3)})

        def lot(items, weight, purity, cost, days):
            for one in items.branch_id - head:
                part = items.filtered(lambda i: i.branch_id == one)
                packet = env["gold.transfer"].create({"branch_id": one.id, "to_id": head.id, "item_ids": [(6, 0, part.ids)], "seal": "S-%04d" % part[0].id,
                                                      "weight_out": sum(part.mapped("gross")) + 14, "packed_id": users["Anil Rao"].id, "witness_id": users["Meera Joshi"].id,
                                                      "carrier": "Own vehicle", "weight_in": sum(part.mapped("gross")) + 14, "seal_ok": True})
                packet.action_send()
                packet.action_receive()
            rec = env["gold.lot"].create({"branch_id": head.id, "melter_id": users["Sunil Das"].id, "witness_id": users["Anil Rao"].id, "cost": cost,
                                          "date": day - timedelta(days=days)})
            items.write({"lot_id": rec.id})
            rec.weight_in = rec.net_in
            rec.action_melt()
            env["gold.bar"].create({"lot_id": rec.id, "weight": weight})
            rec.loss_note = "Lac and solder in old chains"
            rec.action_melted()
            if purity:
                env["gold.test"].create([{"bar_id": rec.bar_ids.id, "method": "xrf", "purity": purity + 0.12, "machine": "XRF 1", "user_id": users["Sunil Das"].id},
                                         {"bar_id": rec.bar_ids.id, "method": "fire", "by": "lab", "purity": purity, "machine": "Example Laboratory", "final": True}])
                rec.action_done()
            return rec

        # A finished cycle: two deals and a doubtful chain, melted, assayed and sold.
        a = deal("Lakshmi Iyer", [("Bangle", 24.310, 0, 91.6), ("Chain", 16.480, 0, 91.2), ("Earrings", 8.920, 1.150, 88.4)])
        b = deal("Ravi Shetty", [("Chain", 31.750, 0, 86.5), ("Ring", 6.240, 0.480, 75.2)], user="Farah Khan")
        c = deal("Thomas Mathew", [("Coin", 20.000, 0, 99.5)])
        for rec, days in ((a, 16), (b, 15), (c, 14)):
            back(rec, days)
        first = lot(a.item_ids | b.item_ids, 85.310, 88.05, 1800, 9)
        second = lot(c.item_ids, 19.980, 99.4, 600, 9)
        buyer = env["res.partner"].create({"name": "Example Refinery", "is_company": True})
        sale = env["gold.sale"].create({"partner_id": buyer.id, "branch_id": head.id, "rate": 13020, "cost": 900, "tax_ids": [(6, 0, [])],
                                        "line_ids": [(0, 0, {"bar_id": bar.id}) for bar in first.bar_ids | second.bar_ids]})
        sale.action_agree()
        sale.line_ids[0].buyer_purity = 87.98
        sale.accepted = True
        sale.action_done()
        self._demo_pay(sale.action_pay(), bank, amount=800000)
        # On the way through: one lot waits for its assay, some items wait in the safe, others are being priced.
        d = deal("Prakash Hegde", [("Necklace", 42.160, 2.300, 90.8), ("Bangle", 18.050, 0, 91.6)])
        back(d, 6)
        lot(d.item_ids, 57.480, 0, 1500, 0)
        e = deal("Kavya Gowda", [("Chain", 12.640, 0, 91.6), ("Pendant", 4.110, 0.350, 83.1)], user="Farah Khan")
        back(e, 5)
        deal("Nazia Begum", [("Bracelet", 14.870, 0, 87.6)], pay=False)
        offer = deal("Thomas Mathew", [("Bangle", 46.200, 0, 91.6)], buy=False)
        offer.action_offer()
        release = env["gold.deal"].create({"customer_id": people["Kavya Gowda"].id, "branch_id": town.id, "kind": "release", "lender": "Example Finance",
                                           "pledge_ref": "PL-1042", "release_amount": 185000, "release_terms": True, "appraiser_id": users["Anil Rao"].id})
        self._demo_pay(release.action_pay_lender(), bank)
        item(release, "Necklace", 28.400, 0, 91.6, users["Anil Rao"])
        release.action_price()
        # Loans
        for name, amount, rows, days, months in (("Lakshmi Iyer", 120000, [("Necklace", 22.300, 1.400, 91.6)], 40, 6), ("Ravi Shetty", 45000, [("Chain", 9.850, 0, 91.6)], 200, 6),
                                                 ("Prakash Hegde", 240000, [("Bangle", 38.600, 0, 91.6)], 178, 6)):
            loan = env["gold.loan"].create({"customer_id": people[name].id, "branch_id": town.id, "amount": amount, "months": months, "interest_rate": 1.1, "declared": True,
                                            "appraiser_id": users["Anil Rao"].id, "purpose": "Household"})
            for row in rows:
                item(loan, *row, users["Anil Rao"])
            self._demo_pay(loan.action_lend(), bank)
            given = day - timedelta(days=days)
            loan.sudo().write({"date": given, "counted_to": given, "due_date": given + timedelta(days=183)})
        # Enquiries
        source = {s.name: s.id for s in env["gold.source"].search([])}
        for name, want, grams, src, hours, state in (("Deepa Nair", "sell", 30, "WhatsApp", 3, "visit"), ("Imran Pasha", "release", 45, "Phone Call", 26, "visit"),
                                                     ("Geetha R", "sell", 12, "Website", 0, "new"), ("Joseph Paul", "loan", 60, "Referral", 0, "new"),
                                                     ("Usha Kiran", "sell", 8, "Search", 0, "lost")):
            env["gold.lead"].create({"name": name, "phone": "+91 90000 4%04d" % len(name), "want": want, "grams": grams, "source_id": source.get(src), "branch_id": town.id,
                                     "user_id": users["Meera Joshi"].id, "visit_at": now + timedelta(hours=hours) if hours else False, "state": state,
                                     "next_call": day if state == "new" else False, "lost_reason": "Went to another shop" if state == "lost" else False})
        statement = env["gold.statement"].create({"user_id": users["Anil Rao"].id})
        statement.action_fill()

    @api.model
    def _demo_pay(self, action, journal, amount=None):
        wizard = self.env["gold.pay"].browse(action["res_id"])
        wizard.write(dict({"journal_id": journal.id, "reference": "UTR 000%d" % wizard.id}, **({"amount": amount} if amount else {})))
        wizard.action_confirm()

    @api.model
    def _demo_accounts(self, branch):
        Account = self.env["account.account"]
        rows = (("stock_account_id", "GOLD1", "Gold in Stock", "asset_current"), ("cost_account_id", "GOLD2", "Cost of Gold Sold", "expense_direct_cost"),
                ("loan_account_id", "GOLD3", "Gold Loans Given", "asset_receivable"), ("interest_account_id", "GOLD4", "Interest on Gold Loans", "income_other"))
        branch.write({field: Account.create({"code": code, "name": name, "account_type": kind, "reconcile": kind == "asset_receivable"}).id
                      for field, code, name, kind in rows})
