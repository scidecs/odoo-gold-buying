# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat


class GoldIncentiveRule(models.Model):
    _name = "gold.incentive.rule"
    _description = "Incentive Rule"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", help="Empty: all branches.")
    who = fields.Selection([("appraiser", "Appraiser"), ("second", "Second Person"), ("handler", "Who Handled the Enquiry"), ("person", "A Fixed Person")],
                           string="For", required=True, default="appraiser")
    user_id = fields.Many2one("res.users", string="Person")
    basis = fields.Selection([("gram", "Per Fine Gram"), ("deal", "Per Deal"), ("amount", "% of the Price Paid"), ("profit", "% of the Profit")],
                             required=True, default="gram")
    value = fields.Float(string="Amount or %", digits=(12, 3), required=True)
    when = fields.Selection([("buy", "When Bought"), ("sale", "When the Metal Is Sold")], string="Earned", required=True, default="sale")
    min_recovery = fields.Float(string="Only From Recovery %", digits=(5, 2), help="Nothing is earned on an item that gave less gold than this.")

    @api.constrains("who", "user_id", "basis", "when", "value")
    def _check_rule(self):
        for rec in self:
            if rec.who == "person" and not rec.user_id:
                raise ValidationError(self.env._("Choose the person of %s.", rec.name))
            if rec.basis == "profit" and rec.when != "sale":
                raise ValidationError(self.env._("The profit is known only when the metal is sold."))
            if rec.value < 0 or rec.basis in ("amount", "profit") and rec.value > 100:
                raise ValidationError(self.env._("Check the amount or percent of %s.", rec.name))


class GoldIncentive(models.Model):
    _name = "gold.incentive"
    _description = "Incentive"
    _order = "date desc, id desc"

    item_id = fields.Many2one("gold.item", required=True, ondelete="cascade", index=True)
    deal_id = fields.Many2one(related="item_id.deal_id", store=True)
    rule_id = fields.Many2one("gold.incentive.rule", string="Rule", required=True, ondelete="restrict")
    user_id = fields.Many2one("res.users", string="Person", required=True, index=True)
    company_id = fields.Many2one("res.company", required=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(required=True)
    recovery = fields.Float(string="Recovery %", digits=(6, 2), **compat.aggregator("avg"))
    amount = fields.Monetary()
    note = fields.Char(string="Why Nothing")
    statement_id = fields.Many2one("gold.statement", ondelete="set null", index=True)

    @api.model
    def _earn(self, items, when):
        """Write down what each person earns on these items. Safe to call again: one line per item and rule."""
        rows = []
        for item in items.sudo().filtered("deal_id"):
            deal = item.deal_id
            for rule in self.env["gold.incentive.rule"].sudo().search([("company_id", "=", item.company_id.id), ("when", "=", when)]):
                if rule.branch_id and rule.branch_id != deal.branch_id or self.sudo().search_count([("item_id", "=", item.id), ("rule_id", "=", rule.id)]):
                    continue
                user = {"appraiser": deal.appraiser_id, "second": deal.second_id, "handler": deal.lead_id.user_id, "person": rule.user_id}[rule.who]
                if not user:
                    continue
                kept, cash = deal._kept().sorted("id"), item.currency_id.round
                place = kept.ids.index(item.id) if item in kept else 0
                amount = {"gram": item.fine * rule.value, "deal": cash(rule.value * (place + 1) / len(kept or item)) - cash(rule.value * place / len(kept or item)), "amount": item.price * rule.value / 100,
                          "profit": max(item.profit, 0.0) * rule.value / 100}[rule.basis]
                low = when == "sale" and rule.min_recovery and item.recovery < rule.min_recovery - 1e-6
                rows.append({"item_id": item.id, "rule_id": rule.id, "user_id": user.id, "company_id": item.company_id.id,
                             "date": item.settled_date if when == "sale" else item.date_bought, "recovery": item.recovery if when == "sale" else 0.0,
                             "amount": 0.0 if low else item.currency_id.round(amount),
                             "note": self.env._("Recovery below %s%%", rule.min_recovery) if low else False})
        return self.sudo().create(rows)


class GoldTarget(models.Model):
    _name = "gold.target"
    _description = "Monthly Target"
    _order = "user_id, grams"

    user_id = fields.Many2one("res.users", string="Person", required=True)
    grams = fields.Float(string="Fine Grams Bought", digits=(12, 3), required=True)
    bonus = fields.Monetary(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")


class GoldStatement(models.Model):
    _name = "gold.statement"
    _description = "Incentive Statement"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "month desc, user_id"

    name = fields.Char(compute="_compute_name", store=True)
    user_id = fields.Many2one("res.users", string="Person", required=True)
    month = fields.Date(required=True, default=lambda self: compat.today(self).replace(day=1))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    line_ids = fields.One2many("gold.incentive", "statement_id", string="Earned")
    grams = fields.Float(string="Fine Grams Bought", readonly=True, digits=(12, 3))
    bonus = fields.Monetary(string="Target Bonus", readonly=True)
    correction = fields.Monetary()
    correction_note = fields.Char(string="Reason for the Correction")
    recovery = fields.Float(string="Average Recovery %", compute="_compute_total", store=True, digits=(6, 2), **compat.aggregator("avg"))
    total = fields.Monetary(compute="_compute_total", store=True)
    state = fields.Selection([("draft", "Draft"), ("ready", "Confirmed"), ("paid", "Paid")], default="draft", required=True, copy=False, tracking=True)

    @api.depends("user_id", "month")
    def _compute_name(self):
        for rec in self:
            rec.name = "%s, %s" % (rec.user_id.name or "", rec.month.strftime("%m/%Y") if rec.month else "")

    @api.depends("line_ids.amount", "line_ids.recovery", "bonus", "correction")
    def _compute_total(self):
        for rec in self:
            rec.total = sum(rec.line_ids.mapped("amount")) + rec.bonus + rec.correction
            sold = [r for r in rec.line_ids.mapped("recovery") if r]
            rec.recovery = sum(sold) / len(sold) if sold else 0.0

    @api.constrains("user_id", "month", "company_id")
    def _check_once(self):
        for rec in self:
            if rec.month.day != 1:
                rec.month = rec.month.replace(day=1)
            if self.search_count([("user_id", "=", rec.user_id.id), ("month", "=", rec.month), ("company_id", "=", rec.company_id.id), ("id", "!=", rec.id)]):
                raise ValidationError(self.env._("%s already has a statement for this month.", rec.user_id.name))

    def write(self, vals):
        if {"correction", "correction_note", "user_id", "month", "line_ids"} & set(vals) and any(r.state != "draft" for r in self):
            raise UserError(self.env._("The statement is confirmed."))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("A confirmed statement is kept."))
        return super().unlink()

    def action_fill(self):
        for rec in self.filtered(lambda r: r.state == "draft"):
            end = rec.month + relativedelta(months=1)
            rec.line_ids.write({"statement_id": False})
            self.env["gold.incentive"].search([("user_id", "=", rec.user_id.id), ("company_id", "=", rec.company_id.id), ("date", "<", end),
                                               ("statement_id", "=", False)]).write({"statement_id": rec.id})
            deals = self.env["gold.deal"].search([("appraiser_id", "=", rec.user_id.id), ("company_id", "=", rec.company_id.id), ("state", "=", "bought"),
                                                  ("date_bought", ">=", rec.month), ("date_bought", "<", end)])
            rec.grams = sum(deals.mapped("fine"))
            hit = self.env["gold.target"].search([("user_id", "=", rec.user_id.id), ("company_id", "=", rec.company_id.id)]).filtered(
                lambda t: rec.grams >= t.grams)
            rec.bonus = max(hit.mapped("bonus"), default=0.0)

    def action_confirm(self):
        for rec in self:
            if rec.correction and not rec.correction_note:
                raise UserError(self.env._("Write the reason for the correction."))
            rec.state = "ready"

    def action_paid(self):
        self.filtered(lambda r: r.state == "ready").write({"state": "paid"})

    def action_reopen(self):
        self.filtered(lambda r: r.state == "ready").write({"state": "draft"})
