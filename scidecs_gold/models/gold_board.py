# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class GoldCount(models.Model):
    _name = "gold.count"
    _description = "Safe Count"
    _order = "date desc, id desc"
    _rec_name = "date"

    date = fields.Date(required=True, readonly=True, default=lambda self: self.env["gold.branch"]._default()._today())
    branch_id = fields.Many2one("gold.branch", required=True, default=lambda self: self.env["gold.branch"]._default())
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    book_pieces = fields.Integer(string="Items in the Books", readonly=True)
    book_weight = fields.Float(string="Weight in the Books", digits=(12, 3), readonly=True)
    pieces = fields.Integer(string="Items Counted")
    weight = fields.Float(string="Weight Counted", digits=(12, 3))
    gap = fields.Float(string="Difference", compute="_compute_gap", store=True, digits=(12, 3))
    note = fields.Char(string="Reason")
    user_id = fields.Many2one("res.users", string="Counted By", default=lambda self: self.env.user, required=True)
    witness_id = fields.Many2one("res.users", string="Second Person")
    done = fields.Boolean(readonly=True, copy=False)

    @api.depends("weight", "book_weight")
    def _compute_gap(self):
        for rec in self:
            rec.gap = rec.weight - rec.book_weight

    def _books(self):
        self.ensure_one()
        items = self.env["gold.item"].sudo().search([("branch_id", "=", self.branch_id.id), ("state", "in", ("held", "pledged"))])
        bars = self.env["gold.bar"].sudo().search([("branch_id", "=", self.branch_id.id), ("state", "in", ("new", "ready"))])
        return len(items) + len(bars), sum(items.mapped("gross")) + sum(bars.mapped("weight"))

    def action_done(self):
        """Compare with the books only after the count is written down, so nobody copies the figure."""
        for rec in self.filtered(lambda r: not r.done):
            if not rec.witness_id or rec.witness_id == rec.user_id:
                raise UserError(self.env._("Two people count the safe."))
            pieces, weight = rec._books()
            if (pieces != rec.pieces or abs(weight - rec.weight) > 0.0105) and not rec.note:
                raise UserError(self.env._("The count doesn't agree with the books. Count again, or write the reason."))
            rec.write({"book_pieces": pieces, "book_weight": weight, "done": True})

    def write(self, vals):
        if any(rec.done for rec in self):
            raise UserError(self.env._("A finished count can't be changed."))
        return super().write(vals)

    def unlink(self):
        if any(rec.done for rec in self):
            raise UserError(self.env._("A finished count is kept."))
        return super().unlink()


class GoldBoard(models.TransientModel):
    _name = "gold.board"
    _description = "Gold Overview"

    name = fields.Char(default=lambda self: self.env._("Today"))
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    rate = fields.Monetary(string="Gold Rate per Gram", compute="_compute_board")
    rate_at = fields.Datetime(string="Entered", compute="_compute_board")
    calls = fields.Integer(string="Calls to Make", compute="_compute_board")
    visits = fields.Integer(string="Visits Today", compute="_compute_board")
    approvals = fields.Integer(string="Offers to Approve", compute="_compute_board")
    to_pay = fields.Monetary(string="To Pay Customers", compute="_compute_board")
    safe_grams = fields.Float(string="Bought Gold in the Safe (g)", compute="_compute_board", digits=(12, 3))
    ready_grams = fields.Float(string="Ready to Melt (g)", compute="_compute_board", digits=(12, 3))
    lots = fields.Integer(string="Lots Not Finished", compute="_compute_board")
    bar_fine = fields.Float(string="Fine Gold in Bars (g)", compute="_compute_board", digits=(12, 3))
    to_get = fields.Monetary(string="To Receive From Buyers", compute="_compute_board")
    loans_late = fields.Integer(string="Loans Late", compute="_compute_board")
    loans_due = fields.Integer(string="Loans Due in 7 Days", compute="_compute_board")
    to_return = fields.Integer(string="Pledges to Give Back", compute="_compute_board")
    claims = fields.Integer(string="Claims Open", compute="_compute_board")

    def _domains(self):
        day = self.env["gold.branch"]._default()._today()
        branch = self.env["gold.branch"]._default()
        soon = day + timedelta(days=7)
        return {
            "calls": ("gold.lead", [("state", "in", ("new", "visit")), ("next_call", "<=", day)]),
            "visits": ("gold.lead", [("state", "=", "visit"), ("visit_at", ">=", fields.Datetime.to_datetime(day) - timedelta(minutes=branch._offset())),
                                     ("visit_at", "<", fields.Datetime.to_datetime(day) + timedelta(days=1) - timedelta(minutes=branch._offset()))]),
            "approvals": ("gold.deal", [("state", "=", "approval")]),
            "to_pay": ("gold.deal", [("state", "=", "bought"), ("due", ">", 0)]),
            "safe_grams": ("gold.item", [("state", "=", "held")]),
            "ready_grams": ("gold.item", [("state", "=", "held"), ("claim", "=", False), "|", ("hold_until", "=", False), ("hold_until", "<=", day)]),
            "lots": ("gold.lot", [("state", "!=", "done")]),
            "bar_fine": ("gold.bar", [("state", "in", ("new", "ready"))]),
            "to_get": ("gold.sale", [("state", "=", "done"), ("due", ">", 0)]),
            "loans_late": ("gold.loan", [("state", "in", ("open", "notice")), ("due_date", "<", day)]),
            "loans_due": ("gold.loan", [("state", "=", "open"), ("due_date", ">=", day), ("due_date", "<=", soon)]),
            "to_return": ("gold.loan", [("state", "=", "closed")]),
            "claims": ("gold.deal", [("claim", "=", True)]),
        }

    def _compute_board(self):
        sums = {"to_pay": "due", "safe_grams": "gross", "ready_grams": "gross", "bar_fine": "fine", "to_get": "due"}
        for rec in self:
            rate = self.env["gold.rate"]._current("gold", rec.company_id or self.env.company)
            rec.rate, rec.rate_at = rate.price, rate.at
            for name, (model, domain) in rec._domains().items():
                if not self.env[model].has_access("read") if hasattr(self.env[model], "has_access") else not self.env[model].check_access_rights("read", False):
                    rec[name] = 0
                    continue
                rows = self.env[model].search(domain + [("company_id", "=", (rec.company_id or self.env.company).id)])
                rec[name] = sum(rows.mapped(sums[name])) if name in sums else len(rows)

    def action_show(self):
        """The records behind a figure. The button carries its name in the context."""
        name = self.env.context.get("gold_figure")
        model, domain = self._domains()[name]
        return {"type": "ir.actions.act_window", "name": self._fields[name]._description_string(self.env), "res_model": model, "view_mode": "list,form",
                "domain": domain}

    @api.model
    def _open(self):
        return {"type": "ir.actions.act_window", "name": self.env._("Today"), "res_model": "gold.board", "view_mode": "form", "res_id": self.create({}).id}
