# -*- coding: utf-8 -*-
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat


class GoldDeal(models.Model):
    _name = "gold.deal"
    _description = "Gold Deal"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Number", readonly=True, copy=False, default="New", index=True)
    kind = fields.Selection([("buy", "Buy"), ("release", "Release and Buy")], default="buy", required=True)
    customer_id = fields.Many2one("gold.customer", required=True, tracking=True, index=True)
    kyc_state = fields.Selection(related="customer_id.kyc_state", string="ID Check")
    twin_note = fields.Char(related="customer_id.twin_note")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", required=True, default=lambda self: self.env["gold.branch"]._default(), tracking=True)
    lead_id = fields.Many2one("gold.lead", readonly=True, copy=False)
    appraiser_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user, tracking=True)
    second_id = fields.Many2one("res.users", string="Second Person")
    state = fields.Selection([("draft", "Checking"), ("approval", "Waiting for Approval"), ("offer", "Offer Made"), ("bought", "Bought"),
                              ("lost", "Not Bought"), ("reversed", "Reversed")], default="draft", required=True, copy=False, tracking=True)
    item_ids = fields.One2many("gold.item", "deal_id", string="Items")
    # Ownership
    owner = fields.Selection([("self", "The Customer"), ("family", "Spouse or Parent")], string="Gold Belongs To", default="self", required=True)
    owner_name = fields.Char(string="Owner's Name")
    consent = fields.Binary(string="Owner's Consent", attachment=True, copy=False)
    consent_name = fields.Char()
    proof = fields.Selection([("bill", "Purchase Bill"), ("pledge", "Pledge Receipt"), ("other", "Other Paper"), ("none", "No Paper")],
                             string="Proof of Ownership", default="none", required=True)
    proof_file = fields.Binary(string="Paper", attachment=True, copy=False)
    proof_name = fields.Char()
    declared = fields.Boolean(string="Declaration Signed", copy=False, tracking=True,
                              help="The customer signed that the gold is theirs, not stolen and not pledged.")
    signature = fields.Image(max_width=800, max_height=400, copy=False)
    # Offer
    fee_percent = fields.Float(string="Your Fee %", digits=(5, 2))
    adjust = fields.Monetary(string="Bargaining", tracking=True, help="More or less than the calculated price.")
    offer_until = fields.Datetime(string="Offer Valid Until", readonly=True, copy=False)
    gross = fields.Float(string="Gross Weight", compute="_compute_totals", store=True, digits=(12, 3))
    net = fields.Float(string="Net Weight", compute="_compute_totals", store=True, digits=(12, 3))
    fine = fields.Float(string="Fine Weight", compute="_compute_totals", store=True, digits=(12, 4))
    purity = fields.Float(string="Average Purity", compute="_compute_totals", store=True, digits=(5, 2), **compat.aggregator("avg"))
    metal_value = fields.Monetary(string="Value at Full Rate", compute="_compute_totals", store=True)
    base_total = fields.Monetary(string="Calculated Price", compute="_compute_totals", store=True)
    fee_amount = fields.Monetary(string="Fee", compute="_compute_totals", store=True)
    total = fields.Monetary(string="Price", compute="_compute_totals", store=True)
    real_margin = fields.Float(string="Margin %", compute="_compute_totals", store=True, digits=(5, 2), groups="scidecs_gold.group_gold_manager",
                               **compat.aggregator("avg"))
    approve_note = fields.Char(string="Needs Approval Because", readonly=True, copy=False)
    approved_id = fields.Many2one("res.users", string="Approved By", readonly=True, copy=False)
    approved_total = fields.Monetary(readonly=True, copy=False)
    lost_reason = fields.Char(tracking=True, copy=False)
    # Release from another lender
    lender = fields.Char()
    pledge_ref = fields.Char(string="Pledge Receipt Number")
    release_amount = fields.Monetary(string="To Pay the Lender", tracking=True)
    release_terms = fields.Boolean(string="Terms Signed", copy=False, help="The customer signed the estimate and what happens if they don't sell.")
    released = fields.Boolean(string="Gold Received From Lender", readonly=True, copy=False)
    release_charge = fields.Monetary(string="Release Charge", readonly=True, copy=False)
    # Money
    money_ids = fields.One2many("gold.money", "deal_id", string="Payments")
    paid = fields.Monetary(string="Paid to Customer", compute="_compute_paid", store=True, help="With what was paid to the lender for them.")
    due = fields.Monetary(string="Still to Pay", compute="_compute_paid", store=True, help="Below zero: the customer owes you.")
    date_bought = fields.Date(readonly=True, copy=False, index=True)
    bill_id = fields.Many2one("account.move", string="Purchase Bill", readonly=True, copy=False, groups="account.group_account_invoice")
    # Claim
    claim = fields.Boolean(string="Claimed", readonly=True, copy=False, tracking=True)
    claim_ref = fields.Char(string="Claim or Police Reference", copy=False)
    claim_note = fields.Text(copy=False)
    path_html = fields.Html(string="Where the Gold Went", compute="_compute_path_html", sanitize=False)
    # Result
    settled_count = fields.Char(string="Items Sold", compute="_compute_result")
    profit = fields.Monetary(string="Profit", compute="_compute_profit", store=True, groups="scidecs_gold.group_gold_manager")
    profit_open = fields.Monetary(string="Expected Profit at Today's Rate", compute="_compute_result", groups="scidecs_gold.group_gold_manager")
    done = fields.Boolean(string="All Sold", compute="_compute_profit", store=True)
    recovery = fields.Float(string="Recovery %", compute="_compute_profit", store=True, digits=(6, 2), **compat.aggregator("avg"))
    note = fields.Text(string="Notes")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.deal") or "New"
            branch = self.env["gold.branch"].browse(vals.get("branch_id"))
            if branch:
                vals["company_id"] = branch.company_id.id
        return super().create(vals_list)

    LOCKED = {"customer_id", "branch_id", "kind", "fee_percent", "adjust", "release_amount", "owner", "owner_name", "appraiser_id", "company_id"}

    def write(self, vals):
        if self.LOCKED & set(vals) and any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("Take the offer back before you change it."))
        if "release_amount" in vals and any(rec.released for rec in self):
            raise UserError(self.env._("The lender has already been paid."))
        if "branch_id" in vals:
            for rec in self:
                rec.item_ids.write({"branch_id": vals["branch_id"]})
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" or rec.item_ids or rec.money_ids for rec in self):
            raise UserError(self.env._("A deal with items or payments is kept. Mark it as not bought instead."))
        return super().unlink()

    @api.constrains("fee_percent", "release_amount")
    def _check_amounts(self):
        for rec in self:
            if not 0 <= rec.fee_percent < 100 or rec.release_amount < 0:
                raise ValidationError(self.env._("The fee goes from 0 to 100% and the amounts can't be below zero."))

    @api.depends("item_ids.gross", "item_ids.net", "item_ids.fine", "item_ids.base_price", "item_ids.metal_value", "item_ids.price", "item_ids.state",
                 "fee_percent")
    def _compute_totals(self):
        for rec in self:
            items = rec.item_ids.filtered(lambda i: i.state != "returned" or rec.state in ("lost", "reversed"))
            rec.gross, rec.net, rec.fine = (sum(items.mapped(f)) for f in ("gross", "net", "fine"))
            rec.purity = rec.fine / rec.net * 100 if rec.net else 0.0
            rec.metal_value, rec.base_total, rec.total = (sum(items.mapped(f)) for f in ("metal_value", "base_price", "price"))
            rec.fee_amount = rec.base_total * rec.fee_percent / 100
            rec.real_margin = (1 - rec.total / rec.metal_value) * 100 if rec.metal_value else 0.0

    @api.depends("money_ids.amount", "money_ids.way", "total", "state", "release_charge")
    def _compute_paid(self):
        for rec in self:
            rec.paid = sum(m.amount if m.way == "out" else -m.amount for m in rec.money_ids)
            rec.due = (rec.total if rec.state == "bought" else 0.0) - rec.release_charge - rec.paid

    @api.depends("item_ids.settled", "item_ids.profit", "item_ids.recovery", "item_ids.got_fine", "state")
    def _compute_profit(self):
        for rec in self:
            items = rec.item_ids.filtered("settled")
            rec.profit = sum(items.mapped("profit"))
            fine = sum(items.mapped("fine"))
            rec.recovery = sum(items.mapped("got_fine")) / fine * 100 if fine else 0.0
            rec.done = bool(rec.state == "bought" and items and items == rec.item_ids.filtered(lambda i: i.state != "returned"))

    @api.depends("item_ids.settled", "item_ids.price", "item_ids.fine")
    def _compute_result(self):
        for rec in self:
            items = rec.item_ids.filtered(lambda i: i.state != "returned")
            sold = items.filtered("settled")
            rec.settled_count = self.env._("%(sold)s of %(all)s", sold=len(sold), all=len(items))
            value = 0.0
            for item in items - sold:
                value += item.fine * self.env["gold.rate"]._current(item.metal, rec.company_id).price - item.price
            rec.profit_open = value if rec.state == "bought" else 0.0

    def _compute_path_html(self):
        for rec in self:
            items = rec.sudo().item_ids
            rows = Markup("").join(
                Markup("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>") % (
                    item.name, item.kind_id.name, dict(item._fields["state"]._description_selection(self.env))[item.state], item._whereabouts())
                for item in items)
            rec.path_html = Markup("<table class='table table-sm'><thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead>"
                                   "<tbody>%s</tbody></table>") % (self.env._("Item"), self.env._("Kind"), self.env._("Now"),
                                                                   self.env._("Where the metal is"), rows) if rec.item_ids else False

    def _kept(self):
        """The items that are part of the deal: not those the customer kept."""
        return self.item_ids.filtered(lambda i: i.state != "returned")

    # ---- Offer

    def _set_rates(self):
        for rec in self:
            for item in rec.item_ids.filtered(lambda i: i.state == "draft"):
                rate = self.env["gold.rate"]._current(item.metal, rec.company_id)
                if not rate:
                    raise UserError(self.env._("Enter today's %s rate first.", item.metal))
                item.with_context(gold_system=True).write({"rate": rate.price})

    def action_price(self):
        """Show the price at the current rate while the items are being checked."""
        self.filtered(lambda r: r.state == "draft")._set_rates()

    def action_offer(self):
        for rec in self:
            if rec.state != "draft":
                continue
            rec.customer_id._ready()
            if not rec._kept():
                raise UserError(self.env._("Add the items first."))
            if rec.kind == "release" and not rec.released:
                raise UserError(self.env._("Pay the lender and collect the gold first."))
            if rec.owner == "family" and not (rec.owner_name and rec.consent):
                raise UserError(self.env._("Add the owner's name and their signed consent."))
            if rec.proof != "none" and not rec.proof_file:
                raise UserError(self.env._("Add a picture of the paper that proves ownership, or choose No Paper."))
            rec._kept()._need_complete(rec.branch_id)
            rec._set_rates()
            if rec.total <= 0:
                raise UserError(self.env._("The price must be above zero."))
            branch, sudo, why = rec.branch_id, rec.sudo(), []
            if branch.approve_above and rec.total > branch.approve_above:
                why.append(self.env._("amount above the limit of the branch"))
            if sudo.real_margin < branch.min_margin - 1e-6:
                why.append(self.env._("margin below %s%%", branch.min_margin))
            if rec.proof == "none" and rec.customer_id.recent_fine:
                why.append(self.env._("no paper, and the customer sold in the last 90 days"))
            if rec.twin_note:
                why.append(self.env._("the customer's details are also on another customer"))
            bank = (rec.customer_id.bank_name or "").strip().lower()
            if bank and bank != rec.customer_id.name.strip().lower():
                why.append(self.env._("the bank account is in another name"))
            ok = not why or rec.approved_id and rec.approved_total == rec.total
            rec.write({"state": "offer" if ok else "approval", "approve_note": "; ".join(why) or False,
                       "offer_until": fields.Datetime.now() + timedelta(minutes=branch.quote_minutes or 1440)})

    def action_approve(self):
        self.env["gold.customer"]._need_manager()
        for rec in self.filtered(lambda r: r.state == "approval"):
            if rec.appraiser_id == self.env.user and len(self.env["gold.branch"]._managers(rec.company_id)) > 1:
                raise UserError(self.env._("Another manager must approve your own offer."))
            rec.write({"state": "offer", "approved_id": self.env.uid, "approved_total": rec.total,
                       "offer_until": fields.Datetime.now() + timedelta(minutes=rec.branch_id.quote_minutes or 1440)})

    def action_back(self):
        """Take the offer back to change something. The rate is set again with the next offer."""
        self.filtered(lambda r: r.state in ("approval", "offer", "lost")).filtered(lambda r: not r.date_bought)._reopen()

    def _reopen(self):
        for rec in self:
            rec.item_ids.filtered(lambda i: i.state == "returned")._go("draft", self.env._("Checked again"))
            rec.write({"state": "draft", "offer_until": False, "approve_note": False})

    def action_buy(self):
        for rec in self:
            if rec.state != "offer":
                raise UserError(self.env._("Make an offer first."))
            if rec.offer_until and rec.offer_until < fields.Datetime.now():
                raise UserError(self.env._("The offer has run out. Take it back and offer again at today's rate."))
            rec.customer_id._ready()
            if not rec.declared:
                raise UserError(self.env._("The customer must sign the declaration first."))
            day = rec.branch_id._today()
            rec.write({"state": "bought", "date_bought": day})
            rec._kept()._go("held", self.env._("Bought with %s", rec.name), date_bought=day,
                             hold_until=day + timedelta(days=rec.branch_id.hold_days))
            rec._make_bill()
            self.env["gold.incentive"]._earn(rec._kept(), "buy")
            if rec.lead_id:
                rec.lead_id.state = "won"

    def _make_bill(self):
        """A posted vendor bill, one line for each item. No tax is added: the seller is a private person."""
        self.ensure_one()
        branch, lines = self.branch_id.sudo(), []
        for item in self._kept():
            vals = {"name": "%s %s, %.3f g, %.2f%%" % (item.name, item.kind_id.name, item.net, item.purity), "quantity": 1.0,
                    "price_unit": item.price, "tax_ids": [(6, 0, [])]}
            if branch.buy_product_id:
                vals["product_id"] = branch.buy_product_id.id
            if branch.stock_account_id:
                vals["account_id"] = branch.stock_account_id.id
            lines.append((0, 0, vals))
        bill = self.env["account.move"].sudo().with_company(self.company_id).create({
            "move_type": "in_invoice", "partner_id": self.customer_id._partner().id, "invoice_date": self.date_bought, "date": self.date_bought,
            "ref": self.name, "currency_id": self.currency_id.id, "invoice_line_ids": lines})
        if self.currency_id.compare_amounts(bill.amount_total, self.total):
            raise UserError(self.env._("The bill of %(bill)s differs from the price of %(deal)s.", bill=bill.amount_total, deal=self.name))
        bill.action_post()
        self.sudo().bill_id = bill
        self._settle_money()

    def _settle_money(self):
        for rec in self.sudo().filtered("bill_id"):
            rec.branch_id._match(rec.bill_id, *rec.money_ids.payment_id)

    def action_lost(self):
        for rec in self:
            if rec.state not in ("draft", "approval", "offer"):
                raise UserError(self.env._("%s is already finished.", rec.name))
            if not rec.lost_reason:
                raise UserError(self.env._("Write why the customer didn't sell."))
            if rec.currency_id.compare_amounts(rec.paid + rec.release_charge, 0) > 0:
                raise UserError(self.env._("The customer must first pay back what you paid the lender. Use Not Selling After Release."))
            rec.item_ids.filtered(lambda i: i.state == "draft")._go("returned", self.env._("Given back to the customer"))
            rec.state = "lost"

    def action_release_charge(self):
        """The customer doesn't sell after the release: they owe the lender's amount and the agreed charge."""
        for rec in self:
            if rec.kind != "release" or not rec.released or rec.state == "bought":
                raise UserError(self.env._("This is only for gold you released from a lender."))
            if not rec.release_charge:
                rec.sudo().release_charge = rec.currency_id.round(rec.release_amount * rec.branch_id.release_charge / 100)

    def _charge_entry(self):
        """The customer paid everything back: invoice the charge and close the books of this deal."""
        for rec in self:
            sudo, partner = rec.sudo(), rec.customer_id._partner()
            moves = [m.payment_id for m in sudo.money_ids]
            if rec.release_charge:
                branch = sudo.branch_id
                income = branch.interest_account_id or self.env["account.journal"].sudo().search(
                    [("type", "=", "sale"), ("company_id", "=", rec.company_id.id)], limit=1).default_account_id
                payable = sudo.money_ids[:1].payment_id.destination_account_id
                moves.append(branch._entry(partner, self.env._("%s: release charge", rec.name),
                                           [(payable, rec.release_charge, 0.0), (income, 0.0, rec.release_charge)]))
            sudo.branch_id._match(*moves)

    def action_reverse(self):
        """Undo a purchase on the same day, while every item is still in the safe."""
        self.env["gold.customer"]._need_manager()
        for rec in self:
            if rec.state != "bought" or rec.date_bought != rec.branch_id._today():
                raise UserError(self.env._("A purchase can be reversed only on the same day."))
            if any(i.state != "held" for i in rec._kept()):
                raise UserError(self.env._("Some items have already left the safe."))
            if rec.currency_id.compare_amounts(rec.paid, 0):
                raise UserError(self.env._("Take the money back first, so that the paid amount is zero."))
            rec.sudo().bill_id._reverse_moves([{"ref": rec.name, "date": rec.date_bought, "invoice_date": rec.date_bought}], cancel=True)
            self.env["gold.incentive"].sudo().search([("item_id", "in", rec.item_ids.ids), ("statement_id", "=", False)]).unlink()
            rec._kept()._go("returned", self.env._("Purchase reversed"))
            rec.state = "reversed"

    # ---- Claims

    def action_claim(self):
        self.env["gold.customer"]._need_manager()
        for rec in self:
            if not rec.claim_ref:
                raise UserError(self.env._("Write the claim or police reference first."))
            rec.claim = True
            rec._kept().with_context(gold_system=True).write({"claim": True})

    def action_claim_end(self):
        self.env["gold.customer"]._need_manager()
        self.write({"claim": False})
        self.item_ids.with_context(gold_system=True).write({"claim": False})

    def action_pay(self):
        self.ensure_one()
        return self.env["gold.pay"]._open(deal=self)

    def action_pay_lender(self):
        self.ensure_one()
        if self.kind != "release" or self.released:
            raise UserError(self.env._("There is nothing to release."))
        self.customer_id._ready()
        if not (self.lender and self.pledge_ref and self.release_amount > 0):
            raise UserError(self.env._("Enter the lender, the pledge receipt number and the amount to pay."))
        if not self.release_terms:
            raise UserError(self.env._("The customer must sign the terms of the release first."))
        if self.branch_id.approve_above and self.release_amount > self.branch_id.approve_above:
            self.env["gold.customer"]._need_manager()
        return self.env["gold.pay"]._open(deal=self, lender=True)


class GoldBranch(models.Model):
    _inherit = "gold.branch"

    @api.model
    def _managers(self, company):
        group = self.env.ref("scidecs_gold.group_gold_manager")
        return self.env["res.users"].sudo().search([(compat.USER_GROUPS_FIELD, "in", group.ids), ("company_ids", "in", company.ids), ("share", "=", False)])


class GoldItem(models.Model):
    _inherit = "gold.item"

    def _whereabouts(self):
        """Follow the metal: safe, lot, bar, buyer."""
        self.ensure_one()
        if self.state == "sold":
            line = self.env["gold.sale.line"].sudo().search([("item_id", "=", self.id)], limit=1)
            return self.env._("Sold as it is to %(buyer)s, %(sale)s", buyer=line.sale_id.partner_id.name, sale=line.sale_id.name)
        if self.lot_id:
            return self.env._("Lot %(lot)s: %(bars)s", lot=self.lot_id.name, bars=", ".join(self.lot_id.sudo().bar_ids.mapped(lambda b: b._whereabouts()))
                              or self.env._("not melted yet"))
        if self.state in ("held", "pledged", "moving", "draft"):
            return self.branch_id.name
        return self.env._("With the customer")

    def action_give_back(self):
        """The customer keeps this piece and sells the others."""
        for rec in self:
            if rec.state != "draft" or not rec.deal_id or rec.deal_id.state != "draft":
                raise UserError(self.env._("Take the offer back first."))
            rec._go("returned", self.env._("Given back to the customer"))


class GoldMoney(models.Model):
    _name = "gold.money"
    _description = "Gold Payment"
    _order = "id desc"

    name = fields.Char(string="Reason", required=True)
    deal_id = fields.Many2one("gold.deal", ondelete="restrict", index=True)
    sale_id = fields.Many2one("gold.sale", ondelete="restrict", index=True)
    loan_id = fields.Many2one("gold.loan", ondelete="restrict", index=True)
    customer_id = fields.Many2one("gold.customer", ondelete="restrict", index=True)
    branch_id = fields.Many2one("gold.branch", required=True)
    company_id = fields.Many2one("res.company", required=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    way = fields.Selection([("out", "Paid"), ("in", "Received")], required=True)
    amount = fields.Monetary(required=True)
    interest = fields.Monetary(string="Interest in It")
    cash = fields.Boolean()
    date = fields.Date(required=True)
    journal_name = fields.Char(string="From or To")
    reference = fields.Char()
    payment_id = fields.Many2one("account.payment", readonly=True, groups="account.group_account_invoice")
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)

    @api.model
    def _cash_today(self, customer, branch):
        """Cash already handed to this customer today, over all their deals. Splitting a deal doesn't lift the limit."""
        rows = self.sudo().search([("customer_id", "=", customer.id), ("cash", "=", True), ("date", "=", branch._today()), ("deal_id", "!=", False)])
        return sum(r.amount if r.way == "out" else -r.amount for r in rows)

    @api.model
    def _record(self, branch, partner, journal, amount, way, name, customer=None, reference=False, supplier=False, extra=None, **owner):
        payment = branch._pay(partner, amount, journal, " ".join(filter(None, [name, reference])), inbound=way == "in", supplier=supplier,
                              **(extra or {}))
        return self.sudo().create(dict({
            "name": name, "branch_id": branch.id, "company_id": branch.company_id.id, "way": way, "amount": amount, "date": branch._today(),
            "cash": journal.sudo().type == "cash", "journal_name": journal.sudo().name, "reference": reference, "payment_id": payment.id,
            "customer_id": customer.id if customer else False, "user_id": self.env.uid}, **owner))
