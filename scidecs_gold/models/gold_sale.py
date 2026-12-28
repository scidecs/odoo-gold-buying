# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat


class GoldSale(models.Model):
    _name = "gold.sale"
    _description = "Gold Sale"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Number", readonly=True, copy=False, default="New")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", required=True, default=lambda self: self.env["gold.branch"]._default())
    partner_id = fields.Many2one("res.partner", string="Buyer", required=True, tracking=True)
    date = fields.Date(string="Sold On", readonly=True, copy=False)
    state = fields.Selection([("draft", "Preparing"), ("agreed", "With the Buyer"), ("done", "Sold"), ("cancel", "Taken Back")], default="draft",
                             required=True, copy=False, tracking=True)
    rate = fields.Monetary(string="Rate per Fine Gram", tracking=True, help="Without tax. It can stay empty until the buyer fixes it.")
    less_percent = fields.Float(string="Buyer's Discount %", digits=(5, 2))
    cost = fields.Monetary(string="Transport and Other Costs")
    line_ids = fields.One2many("gold.sale.line", "sale_id", string="Bars and Items")
    weight = fields.Float(compute="_compute_totals", store=True, digits=(12, 3))
    fine = fields.Float(string="Fine Weight", compute="_compute_totals", store=True, digits=(12, 4))
    amount = fields.Monetary(string="Amount Without Tax", compute="_compute_totals", store=True)
    tax_ids = fields.Many2many("account.tax", string="Taxes", check_company=True, domain="[('type_tax_use', '=', 'sale')]",
                               default=lambda self: self.env["gold.branch"]._default().sudo().sale_tax_ids)
    accepted = fields.Boolean(string="Buyer's Purity Accepted", copy=False, tracking=True)
    invoice_id = fields.Many2one("account.move", readonly=True, copy=False, groups="account.group_account_invoice")
    total = fields.Monetary(string="Invoice Total", readonly=True, copy=False)
    money_ids = fields.One2many("gold.money", "sale_id", string="Payments")
    paid = fields.Monetary(string="Received", compute="_compute_paid", store=True)
    due = fields.Monetary(string="Still to Receive", compute="_compute_paid", store=True)
    note = fields.Text(string="Notes")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.sale") or "New"
        return super().create(vals_list)

    @api.depends("line_ids.weight", "line_ids.settled_fine", "line_ids.amount")
    def _compute_totals(self):
        for rec in self:
            rec.weight, rec.fine, rec.amount = (sum(rec.line_ids.mapped(f)) for f in ("weight", "settled_fine", "amount"))

    @api.depends("money_ids.amount", "money_ids.way", "total")
    def _compute_paid(self):
        for rec in self:
            rec.paid = sum(m.amount if m.way == "in" else -m.amount for m in rec.money_ids)
            rec.due = rec.total - rec.paid

    @api.constrains("rate", "less_percent", "cost")
    def _check_amounts(self):
        for rec in self:
            if rec.rate < 0 or rec.cost < 0 or not 0 <= rec.less_percent < 100:
                raise ValidationError(self.env._("Check the rate, the discount and the costs."))

    def write(self, vals):
        if {"rate", "less_percent", "cost", "line_ids", "partner_id", "tax_ids", "branch_id"} & set(vals) and any(r.state in ("done", "cancel") for r in self):
            raise UserError(self.env._("This sale is finished."))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("A sale that left the safe is kept."))
        return super().unlink()

    def action_agree(self):
        """The bars go to the buyer. The rate and the buyer's own assay may follow."""
        for rec in self:
            if rec.state != "draft" or not rec.line_ids:
                raise UserError(self.env._("Add the bars first."))
            rec.line_ids.item_id._need_free()
            if any(b.state != "ready" for b in rec.line_ids.bar_id):
                raise UserError(self.env._("Only tested bars in the safe can be sold."))
            rec.state = "agreed"
            rec.line_ids.bar_id._go("sale", self.env._("Given to %(buyer)s with %(sale)s", buyer=rec.partner_id.name, sale=rec.name))
            rec.line_ids.item_id._go("moving", self.env._("Given to %(buyer)s with %(sale)s", buyer=rec.partner_id.name, sale=rec.name))

    def action_take_back(self):
        for rec in self:
            if rec.state != "agreed" or rec.money_ids:
                raise UserError(self.env._("Only bars that are not invoiced or paid can be taken back."))
            rec.line_ids.bar_id._go("ready", self.env._("Back from %s", rec.partner_id.name))
            rec.line_ids.item_id._go("held", self.env._("Back from %s", rec.partner_id.name))
            rec.state = "cancel"

    def action_done(self):
        for rec in self:
            if rec.state != "agreed":
                raise UserError(self.env._("Hand the bars over first."))
            if rec.rate <= 0:
                raise UserError(self.env._("Fix the rate with the buyer first."))
            if not rec.accepted and any(l.gap < -0.005 for l in rec.line_ids):
                raise UserError(self.env._("The buyer found less gold than your assay. Accept it, or enter the reading of a second laboratory."))
            branch, sudo = rec.branch_id.sudo(), rec.sudo()
            lines = []
            for line in sudo.line_ids:
                thing = line.bar_id or line.item_id
                product = branch.bar_product_id if line.bar_id else branch.item_product_id
                vals = {"name": self.env._("%(name)s: %(weight).3f g at %(purity).2f%%, %(fine).3f g fine", name=thing.name, weight=line.weight,
                                           purity=line.settled_purity, fine=line.settled_fine),
                        "quantity": 1.0, "price_unit": line.amount, "tax_ids": [(6, 0, sudo.tax_ids.ids)]}
                if product:
                    vals["product_id"] = product.id
                lines.append((0, 0, vals))
            day = rec.branch_id._today()
            invoice = self.env["account.move"].sudo().with_company(rec.company_id).create({
                "move_type": "out_invoice", "partner_id": rec.partner_id.id, "invoice_date": day, "ref": rec.name,
                "currency_id": rec.currency_id.id, "invoice_line_ids": lines})
            invoice.action_post()
            sudo.write({"invoice_id": invoice.id, "total": invoice.amount_total, "date": day})
            rec.state = "done"
            if branch.stock_account_id and branch.cost_account_id:
                cost = rec.currency_id.round(sum(l.bar_id._paid_cost() if l.bar_id else l.item_id.price for l in sudo.line_ids))
                if cost:
                    branch._entry(rec.partner_id, self.env._("%s: cost of gold sold", rec.name),
                                  [(branch.cost_account_id, cost, 0.0), (branch.stock_account_id, 0.0, cost)])
            sudo.line_ids.bar_id._go("sold", self.env._("Sold with %s", rec.name))
            for line in sudo.line_ids.filtered("item_id"):
                line.item_id._go("sold", self.env._("Sold as it is with %s", rec.name))
                line.item_id._result(line.amount - line.cost_share, line.settled_fine, 0.0, day)
            sudo.line_ids.bar_id._feedback()
            rec._settle_money()

    def _settle_money(self):
        for rec in self.sudo().filtered("invoice_id"):
            rec.branch_id._match(rec.invoice_id, *rec.money_ids.payment_id)

    def action_pay(self):
        self.ensure_one()
        return self.env["gold.pay"]._open(sale=self)


class GoldSaleLine(models.Model):
    _name = "gold.sale.line"
    _description = "Gold Sale Line"

    sale_id = fields.Many2one("gold.sale", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="sale_id.company_id", store=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    bar_id = fields.Many2one("gold.bar", string="Bar", ondelete="restrict", index=True)
    item_id = fields.Many2one("gold.item", string="Item Sold as It Is", ondelete="restrict", index=True)
    weight = fields.Float(compute="_compute_weight", store=True, digits=(12, 3))
    purity = fields.Float(string="Our Purity", compute="_compute_weight", store=True, digits=(5, 2), **compat.aggregator("avg"))
    buyer_purity = fields.Float(string="Buyer's Purity", digits=(5, 2), **compat.aggregator("avg"))
    referee_purity = fields.Float(string="Second Laboratory", digits=(5, 2), **compat.aggregator("avg"))
    settled_purity = fields.Float(string="Purity Paid", compute="_compute_amount", store=True, digits=(5, 2), **compat.aggregator("avg"))
    gap = fields.Float(string="Difference", compute="_compute_amount", store=True, digits=(6, 2), **compat.aggregator("avg"))
    settled_fine = fields.Float(string="Fine Weight Paid", compute="_compute_amount", store=True, digits=(12, 4))
    amount = fields.Monetary(compute="_compute_amount", store=True)
    cost_share = fields.Monetary(compute="_compute_cost_share")

    @api.depends("bar_id.weight", "bar_id.purity", "item_id.net", "item_id.purity")
    def _compute_weight(self):
        for rec in self:
            rec.weight = rec.bar_id.weight or rec.item_id.net
            rec.purity = rec.bar_id.purity or rec.item_id.purity

    @api.depends("weight", "purity", "buyer_purity", "referee_purity", "sale_id.rate", "sale_id.less_percent")
    def _compute_amount(self):
        for rec in self:
            rec.settled_purity = rec.referee_purity or rec.buyer_purity or rec.purity
            rec.gap = rec.settled_purity - rec.purity
            rec.settled_fine = rec.weight * rec.settled_purity / 100
            rec.amount = rec.currency_id.round(rec.settled_fine * rec.sale_id.rate * (1 - rec.sale_id.less_percent / 100)) if rec.currency_id else 0.0

    @api.depends("amount", "sale_id.cost", "sale_id.amount")
    def _compute_cost_share(self):
        for rec in self:
            rec.cost_share = rec.sale_id.cost * rec.amount / rec.sale_id.amount if rec.sale_id.amount else 0.0

    @api.constrains("bar_id", "item_id", "buyer_purity", "referee_purity")
    def _check_line(self):
        for rec in self:
            if bool(rec.bar_id) == bool(rec.item_id):
                raise ValidationError(self.env._("Choose one bar or one item on each line."))
            if not 0 <= rec.buyer_purity <= 100 or not 0 <= rec.referee_purity <= 100:
                raise ValidationError(self.env._("A purity goes from 0 to 100%."))
            thing = "bar_id" if rec.bar_id else "item_id"
            if self.search_count([(thing, "=", rec[thing].id), ("id", "!=", rec.id), ("sale_id.state", "!=", "cancel")]):
                raise ValidationError(self.env._("%s is already on another sale.", rec[thing].name))

    def _locked(self, vals=None):
        for rec in self:
            state = rec.sale_id.state
            if state in ("done", "cancel") or state == "agreed" and (vals is None or {"bar_id", "item_id"} & set(vals)):
                raise UserError(self.env._("The bars of %s can't be changed any more.", rec.sale_id.name))

    def write(self, vals):
        if {"bar_id", "item_id", "buyer_purity", "referee_purity", "sale_id"} & set(vals):
            self._locked(vals)
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._locked()
        return lines

    def unlink(self):
        self._locked()
        return super().unlink()


class GoldBar(models.Model):
    _inherit = "gold.bar"

    def _paid_cost(self):
        """What was paid for the metal in this bar."""
        self.ensure_one()
        lot = self.lot_id
        total = sum(lot.item_ids.mapped("price")) + sum(b._paid_cost() for b in lot.in_bar_ids)
        return total * self.fine / lot.fine_out if lot.fine_out else 0.0
