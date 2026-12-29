# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat
from .gold_branch import METALS


class GoldTransfer(models.Model):
    _name = "gold.transfer"
    _description = "Sealed Packet"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Number", readonly=True, copy=False, default="New")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    branch_id = fields.Many2one("gold.branch", string="From", required=True, default=lambda self: self.env["gold.branch"]._default())
    to_id = fields.Many2one("gold.branch", string="To", required=True)
    item_ids = fields.Many2many("gold.item", string="Items")
    seal = fields.Char(string="Seal Number", copy=False)
    packed_id = fields.Many2one("res.users", string="Packed By", default=lambda self: self.env.user)
    witness_id = fields.Many2one("res.users", string="Second Person")
    carrier = fields.Char(string="Carried By")
    weight = fields.Float(string="Weight of the Items", compute="_compute_weight", store=True, digits=(12, 3))
    weight_out = fields.Float(string="Sealed Weight", digits=(12, 3), help="The whole packet on the scale.")
    weight_in = fields.Float(string="Weight on Arrival", digits=(12, 3))
    seal_ok = fields.Boolean(string="Seal Unbroken", copy=False)
    gap_note = fields.Char(string="Reason for the Difference")
    sent_at = fields.Datetime(readonly=True, copy=False)
    received_at = fields.Datetime(readonly=True, copy=False)
    received_id = fields.Many2one("res.users", string="Opened By", readonly=True, copy=False)
    state = fields.Selection([("draft", "Packing"), ("sent", "On the Way"), ("done", "Received")], default="draft", required=True, copy=False,
                             tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.transfer") or "New"
        return super().create(vals_list)

    @api.depends("item_ids.gross")
    def _compute_weight(self):
        for rec in self:
            rec.weight = sum(rec.item_ids.mapped("gross"))

    @api.constrains("branch_id", "to_id")
    def _check_branches(self):
        for rec in self:
            if rec.branch_id == rec.to_id:
                raise ValidationError(self.env._("Choose another branch to send to."))

    def write(self, vals):
        if {"item_ids", "branch_id", "to_id", "seal", "weight_out"} & set(vals) and any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("The packet is already sealed."))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("A packet that was sent is kept."))
        return super().unlink()

    def action_send(self):
        for rec in self:
            if rec.state != "draft" or not rec.item_ids:
                raise UserError(self.env._("Put items into the packet first."))
            if any(i.branch_id != rec.branch_id for i in rec.item_ids):
                raise UserError(self.env._("Some items are not at %s.", rec.branch_id.name))
            held = rec.item_ids.filtered(lambda i: i.claim or i.state != "held")
            if held:
                raise UserError(self.env._("These items can't be sent: %s.", ", ".join(held.mapped("name"))))
            if not rec.seal or rec.weight_out <= 0:
                raise UserError(self.env._("Enter the seal number and the sealed weight."))
            if not rec.witness_id or rec.witness_id == rec.packed_id:
                raise UserError(self.env._("A second person must see the packing."))
            rec.write({"state": "sent", "sent_at": fields.Datetime.now()})
            rec.item_ids._go("moving", self.env._("Sent in %(packet)s, seal %(seal)s", packet=rec.name, seal=rec.seal))

    def action_receive(self):
        for rec in self:
            if rec.state != "sent":
                raise UserError(self.env._("This packet is not on the way."))
            if rec.weight_in <= 0:
                raise UserError(self.env._("Weigh the packet before you open it."))
            if (abs(rec.weight_in - rec.weight_out) > 0.0105 or not rec.seal_ok) and not rec.gap_note:
                raise UserError(self.env._("The weight or the seal is not as it was sent. Write the reason."))
            rec.write({"state": "done", "received_at": fields.Datetime.now(), "received_id": self.env.uid})
            rec.item_ids._go("held", self.env._("Received in %s", rec.name), branch_id=rec.to_id.id)


class GoldLot(models.Model):
    _name = "gold.lot"
    _description = "Melting Lot"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Lot", readonly=True, copy=False, default="New")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", required=True, default=lambda self: self.env["gold.branch"].search(
        [("company_id", "=", self.env.company.id), ("head_office", "=", True)], limit=1) or self.env["gold.branch"]._default())
    metal = fields.Selection(METALS, required=True, default="gold")
    date = fields.Date(default=lambda self: compat.today(self))
    state = fields.Selection([("draft", "Choosing Items"), ("melting", "In the Furnace"), ("melted", "Waiting for Assay"), ("done", "Done")],
                             default="draft", required=True, copy=False, tracking=True)
    item_ids = fields.One2many("gold.item", "lot_id", string="Items")
    in_bar_ids = fields.One2many("gold.bar", "into_lot_id", string="Bars Melted Again")
    bar_ids = fields.One2many("gold.bar", "lot_id", string="Bars Made")
    photo_ids = fields.One2many("gold.photo", "lot_id", string="Photos")
    melter_id = fields.Many2one("res.users", string="Melted By", default=lambda self: self.env.user)
    witness_id = fields.Many2one("res.users", string="Second Person")
    refiner = fields.Char(string="Outside Refiner")
    cost = fields.Monetary(string="Cost of Melting and Assay", tracking=True)
    dust = fields.Float(string="Gold From Dust Added", digits=(12, 3), help="Metal recovered from sweepings and added to this lot. Included in the bar.")
    count = fields.Integer(string="Pieces", compute="_compute_in", store=True)
    gross_in = fields.Float(string="Gross Weight", compute="_compute_in", store=True, digits=(12, 3))
    net_in = fields.Float(string="Net Weight", compute="_compute_in", store=True, digits=(12, 3))
    fine_in = fields.Float(string="Expected Fine Weight", compute="_compute_in", store=True, digits=(12, 4))
    purity_in = fields.Float(string="Expected Purity", compute="_compute_in", store=True, digits=(5, 2), help="Average purity of the items by net weight.",
                             **compat.aggregator("avg"))
    paid_in = fields.Monetary(string="Paid for the Items", compute="_compute_in", store=True, groups="scidecs_gold.group_gold_manager")
    weight_in = fields.Float(string="Weight Before Melting", digits=(12, 3), copy=False)
    weight_out = fields.Float(string="Weight of the Bars", compute="_compute_out", store=True, digits=(12, 3))
    loss = fields.Float(string="Weight Lost", compute="_compute_out", store=True, digits=(12, 3))
    loss_percent = fields.Float(string="Lost %", compute="_compute_out", store=True, digits=(6, 2), **compat.aggregator("avg"))
    loss_note = fields.Char(string="Reason for the Loss")
    fine_out = fields.Float(string="Fine Weight Found", compute="_compute_out", store=True, digits=(12, 4))
    purity_out = fields.Float(string="Purity Found", compute="_compute_out", store=True, digits=(5, 2), **compat.aggregator("avg"))
    purity_gap = fields.Float(string="Purity Difference", compute="_compute_out", store=True, digits=(6, 2), **compat.aggregator("avg"))
    recovery = fields.Float(string="Recovery %", compute="_compute_out", store=True, digits=(6, 2), help="Fine weight found against the fine weight you paid for.",
                            **compat.aggregator("avg"))
    profit = fields.Monetary(compute="_compute_profit", groups="scidecs_gold.group_gold_manager")
    note = fields.Text(string="Notes")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.lot") or "New"
        return super().create(vals_list)

    @api.depends("item_ids.net", "item_ids.fine", "item_ids.gross", "item_ids.price", "in_bar_ids.weight", "in_bar_ids.fine", "dust")
    def _compute_in(self):
        for rec in self:
            items, bars = rec.item_ids, rec.in_bar_ids
            rec.count = sum(items.mapped("pieces")) + len(bars)
            rec.gross_in = sum(items.mapped("gross")) + sum(bars.mapped("weight"))
            rec.net_in = sum(items.mapped("net")) + sum(bars.mapped("weight")) + rec.dust
            rec.fine_in = sum(items.mapped("fine")) + sum(bars.mapped("fine"))
            weighed = rec.net_in - rec.dust
            rec.purity_in = rec.fine_in / weighed * 100 if weighed else 0.0
            rec.paid_in = sum(items.mapped("price"))

    @api.depends("bar_ids.weight", "bar_ids.fine", "net_in", "fine_in", "purity_in", "state")
    def _compute_out(self):
        for rec in self:
            rec.weight_out = sum(rec.bar_ids.mapped("weight"))
            rec.fine_out = sum(rec.bar_ids.mapped("fine"))
            known = rec.weight_out and all(rec.bar_ids.mapped("purity"))
            rec.loss = rec.net_in - rec.weight_out if rec.weight_out else 0.0
            rec.loss_percent = rec.loss / rec.net_in * 100 if rec.net_in else 0.0
            rec.purity_out = rec.fine_out / rec.weight_out * 100 if known else 0.0
            rec.purity_gap = rec.purity_out - rec.purity_in if known else 0.0
            rec.recovery = rec.fine_out / rec.fine_in * 100 if known and rec.fine_in else 0.0

    def _compute_profit(self):
        for rec in self:
            rec.profit = sum(rec.item_ids.mapped("profit"))

    def write(self, vals):
        if {"item_ids", "in_bar_ids", "metal", "branch_id", "weight_in", "dust"} & set(vals) and any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("The lot is already in the furnace."))
        if "cost" in vals and any(rec.state == "done" and rec.item_ids.filtered("settled") for rec in self):
            raise UserError(self.env._("The bars of this lot are sold. Its cost can't be changed."))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("A lot that was melted is kept."))
        return super().unlink()

    def action_fill(self):
        """Add every free item at this branch. Items in doubt stay out, so they can be melted alone."""
        for rec in self.filtered(lambda r: r.state == "draft"):
            day = rec.branch_id._today()
            found = self.env["gold.item"].search([
                ("state", "=", "held"), ("claim", "=", False), ("lot_id", "=", False), ("branch_id", "=", rec.branch_id.id), ("metal", "=", rec.metal),
                ("doubt", "=", False), "|", ("hold_until", "=", False), ("hold_until", "<=", day)])
            if not found:
                raise UserError(self.env._("No item is ready to be melted. Items stay in the safe until their keeping days are over."))
            found.lot_id = rec

    def action_melt(self):
        for rec in self:
            if rec.state != "draft" or not (rec.item_ids or rec.in_bar_ids):
                raise UserError(self.env._("Choose the items first."))
            rec.item_ids._need_free()
            if any(b.state not in ("ready",) for b in rec.in_bar_ids):
                raise UserError(self.env._("Only tested bars that are not sold can be melted again."))
            wrong = rec.item_ids.filtered(lambda i: i.branch_id != rec.branch_id or i.metal != rec.metal)
            if wrong:
                raise UserError(self.env._("These items are at another branch or of another metal: %s.", ", ".join(wrong.mapped("name"))))
            if len(rec.item_ids) > 1 and rec.item_ids.filtered("doubt"):
                raise UserError(self.env._("An item marked Melt Alone needs its own lot."))
            if rec.weight_in <= 0:
                raise UserError(self.env._("Enter the weight before melting."))
            if not rec.witness_id or rec.witness_id == rec.melter_id:
                raise UserError(self.env._("A second person must see the melting."))
            rec.state = "melting"
            rec.item_ids._go("lot", self.env._("Put into %s", rec.name))
            rec.in_bar_ids._go("remelt", self.env._("Put into %s", rec.name))

    def action_undo(self):
        for rec in self:
            if rec.state != "melting" or rec.bar_ids:
                raise UserError(self.env._("A lot can be taken back only before the first bar is entered."))
            rec.item_ids._go("held", self.env._("Taken out of %s", rec.name))
            rec.in_bar_ids._go("ready", self.env._("Taken out of %s", rec.name))
            rec.state = "draft"

    def action_melted(self):
        for rec in self:
            if rec.state != "melting" or not rec.bar_ids or any(b.weight <= 0 for b in rec.bar_ids):
                raise UserError(self.env._("Enter each bar with its weight."))
            if rec.weight_out > rec.weight_in + 0.0105:
                raise UserError(self.env._("The bars weigh more than what went into the furnace."))
            if rec.loss_percent > rec.branch_id.max_loss and not rec.loss_note:
                raise UserError(self.env._("%.2f%% of the weight is missing. Write the reason.", rec.loss_percent))
            rec.state = "melted"
            rec.item_ids._go("melted", self.env._("Melted into %s", ", ".join(rec.bar_ids.mapped("name"))))

    def action_done(self):
        for rec in self:
            if rec.state != "melted":
                raise UserError(self.env._("Melt the lot first."))
            missing = rec.bar_ids.filtered(lambda b: not b.purity or not b.test_ids)
            if missing:
                raise UserError(self.env._("Enter the assay of %s first.", ", ".join(missing.mapped("name"))))
            rec.state = "done"
            rec.bar_ids._go("ready", self.env._("Assay entered"))


class GoldBar(models.Model):
    _name = "gold.bar"
    _description = "Gold Bar"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Bar Number", readonly=True, copy=False, default="New", index=True)
    lot_id = fields.Many2one("gold.lot", string="Made From", required=True, ondelete="cascade", index=True)
    into_lot_id = fields.Many2one("gold.lot", string="Melted Again In", ondelete="restrict", index=True, copy=False)
    company_id = fields.Many2one(related="lot_id.company_id", store=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one(related="lot_id.branch_id", store=True, string="Is at")
    metal = fields.Selection(related="lot_id.metal", store=True)
    weight = fields.Float(digits=(12, 3), tracking=True)
    image = fields.Image(string="Photo", max_width=1600, max_height=1600)
    test_ids = fields.One2many("gold.test", "bar_id", string="Assays")
    purity = fields.Float(string="Purity %", compute="_compute_purity", store=True, digits=(5, 2), **compat.aggregator("avg"))
    fine = fields.Float(string="Fine Weight", compute="_compute_purity", store=True, digits=(12, 4))
    expected = fields.Float(string="Expected Purity", related="lot_id.purity_in")
    state = fields.Selection([("new", "Waiting for Assay"), ("ready", "In the Safe"), ("sale", "Being Sold"), ("sold", "Sold"),
                              ("remelt", "Melted Again")], default="new", required=True, copy=False, tracking=True)
    sale_line_ids = fields.One2many("gold.sale.line", "bar_id")
    log_ids = fields.One2many("gold.log", "bar_id", string="Path", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if self.env["gold.lot"].browse(vals.get("lot_id")).state != "melting":
                raise UserError(self.env._("Bars are entered while the lot is in the furnace."))
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.bar") or "New"
        return super().create(vals_list)

    def write(self, vals):
        if {"weight", "lot_id"} & set(vals) and any(rec.lot_id.state != "melting" for rec in self):
            raise UserError(self.env._("The weight of a finished bar can't be changed."))
        return super().write(vals)

    def unlink(self):
        if any(rec.lot_id.state != "melting" for rec in self):
            raise UserError(self.env._("A finished bar is kept."))
        return super().unlink()

    @api.depends("weight", "test_ids.purity", "test_ids.final")
    def _compute_purity(self):
        for rec in self:
            chosen = rec.test_ids.filtered("final")[-1:] or rec.test_ids[-1:]
            rec.purity = chosen.purity
            rec.fine = rec.weight * chosen.purity / 100

    def _go(self, state, note):
        self.env["gold.log"].sudo().create([{"bar_id": rec.id, "note": note, "weight": rec.weight, "branch_id": rec.branch_id.id,
                                             "company_id": rec.company_id.id, "user_id": self.env.uid} for rec in self])
        self.write({"state": state})

    def action_open(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "gold.bar", "res_id": self.id, "view_mode": "form"}

    def _whereabouts(self):
        self.ensure_one()
        if self.into_lot_id and self.state == "remelt":
            return self.env._("%(bar)s, melted again in %(lot)s: %(bars)s", bar=self.name, lot=self.into_lot_id.name,
                              bars=", ".join(b._whereabouts() for b in self.into_lot_id.bar_ids))
        line = self.sale_line_ids.filtered(lambda l: l.sale_id.state in ("agreed", "done"))[:1]
        if line:
            return self.env._("%(bar)s, sold to %(buyer)s with %(sale)s", bar=self.name, buyer=line.sale_id.partner_id.name, sale=line.sale_id.name)
        return self.env._("%(bar)s, at %(branch)s", bar=self.name, branch=self.branch_id.name)

    def _outcome(self):
        """(money, fine weight paid for, later costs, last day) for this bar, or None while part of it is unsold."""
        self.ensure_one()
        if self.state == "sold":
            line = self.sale_line_ids.filtered(lambda l: l.sale_id.state == "done")[:1]
            return line.amount - line.cost_share, line.settled_fine, 0.0, line.sale_id.date
        if self.state != "remelt":
            return None
        lot = self.into_lot_id
        parts = [bar._outcome() for bar in lot.bar_ids] if lot.state == "done" else [None]
        if None in parts:
            return None
        share = self.fine / lot.fine_in if lot.fine_in else 0.0
        return (share * sum(p[0] for p in parts), share * sum(p[1] for p in parts), share * (lot.cost + sum(p[2] for p in parts)), max(p[3] for p in parts))

    def _feedback(self):
        """Carry the result of sold bars back to the items they were made of."""
        lots, seen = self.lot_id, self.env["gold.lot"]
        while lots:
            for lot in lots:
                parts = [bar._outcome() for bar in lot.bar_ids]
                if None in parts:
                    continue
                money = sum(p[0] for p in parts)
                fine = sum(p[1] for p in parts)
                cost = lot.cost + sum(p[2] for p in parts)
                day = max(p[3] for p in parts)
                for item in lot.item_ids:
                    share = item.fine / lot.fine_in if lot.fine_in else 0.0
                    item._result(money * share, fine * share, cost * share, day)
            seen |= lots
            lots = lots.in_bar_ids.lot_id - seen


class GoldItem(models.Model):
    _inherit = "gold.item"

    def _result(self, money, fine, cost, day):
        """Split the profit of one item into four parts that always add up to it."""
        self.ensure_one()
        item, cur = self.sudo(), self.currency_id
        margin = cur.round(item.fine * item.rate - item.price)
        purity = cur.round((fine - item.fine) * item.rate)
        profit = cur.round(money - item.price - cost)
        cost = cur.round(cost)
        item.with_context(gold_system=True).write({
            "settled": True, "settled_date": day, "got_fine": fine, "recovery": fine / item.fine * 100 if item.fine else 0.0,
            "sale_amount": cur.round(money), "part_margin": margin, "part_purity": purity, "part_cost": -cost, "profit": profit,
            "part_rate": profit - margin - purity + cost})
        self.env["gold.incentive"]._earn(item, "sale")
