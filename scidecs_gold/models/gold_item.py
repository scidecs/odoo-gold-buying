# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import code128, compat
from .gold_branch import METALS

PURE = [("24", "24K", 99.9), ("22", "22K", 91.6), ("20", "20K", 83.3), ("18", "18K", 75.0), ("14", "14K", 58.5)]
METHODS = [("hallmark", "Hallmark"), ("stone", "Touchstone"), ("xrf", "XRF Machine"), ("density", "Density"), ("melt", "Melt Test"),
           ("fire", "Fire Assay")]
STATES = [("draft", "Being Checked"), ("returned", "Given Back"), ("held", "In the Safe"), ("pledged", "Pledged"), ("moving", "On the Way"),
          ("lot", "In a Melting Lot"), ("melted", "Melted"), ("sold", "Sold as It Is"), ("released", "Released"), ("auctioned", "Auctioned")]


class GoldKind(models.Model):
    _name = "gold.kind"
    _description = "Kind of Item"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    bar = fields.Boolean(string="Bar or Bullion", help="Can be bought, but not pledged.")
    coin = fields.Boolean()


class GoldItem(models.Model):
    _name = "gold.item"
    _description = "Gold Item"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _rec_names_search = ["name", "description", "huid"]

    name = fields.Char(string="Item Number", readonly=True, copy=False, default="New", index=True)
    kind_id = fields.Many2one("gold.kind", string="Kind", required=True)
    description = fields.Char(help="What makes this piece easy to recognise.")
    metal = fields.Selection(METALS, required=True, default="gold")
    pieces = fields.Integer(default=1, required=True)
    image = fields.Image(string="Photo", max_width=1600, max_height=1600, copy=False)
    scale_image = fields.Image(string="Photo on the Scale", max_width=1600, max_height=1600, copy=False)
    photo_ids = fields.One2many("gold.photo", "item_id", string="More Photos")
    huid = fields.Char(string="HUID", help="The hallmark number, as read by you. It is not looked up.")
    damage = fields.Char(string="Damage or Defects")
    # Where it belongs
    deal_id = fields.Many2one("gold.deal", string="Deal", ondelete="restrict", index=True)
    loan_id = fields.Many2one("gold.loan", string="Loan", ondelete="restrict", index=True)
    customer_id = fields.Many2one("gold.customer", compute="_compute_owner", store=True, index=True)
    appraiser_id = fields.Many2one("res.users", compute="_compute_owner", store=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", string="Is at", required=True, default=lambda self: self.env["gold.branch"]._default())
    state = fields.Selection(STATES, default="draft", required=True, copy=False, tracking=True)
    lot_id = fields.Many2one("gold.lot", string="Melting Lot", copy=False, ondelete="restrict", index=True)
    # Weight
    gross = fields.Float(string="Gross Weight", digits=(12, 3), tracking=True)
    stone = fields.Float(string="Stones", digits=(12, 3), tracking=True)
    other_less = fields.Float(string="Other Deductions", digits=(12, 3), tracking=True, help="Lac, wax, thread, enamel, fastenings.")
    net = fields.Float(string="Net Weight", compute="_compute_net", store=True, digits=(12, 3))
    # Purity
    test_ids = fields.One2many("gold.test", "item_id", string="Purity Tests")
    purity = fields.Float(string="Purity %", digits=(5, 2), compute="_compute_purity", store=True, readonly=False, tracking=True)
    test_gap = fields.Float(string="Tests Differ By", digits=(5, 2), compute="_compute_test_gap", store=True)
    method = fields.Selection(METHODS, string="Tested With", compute="_compute_test_gap", store=True)
    machine = fields.Char(compute="_compute_test_gap", store=True)
    doubt = fields.Boolean(string="Melt Alone", help="Its purity is in doubt. Melted alone, the assay shows the truth about this item.")
    fine = fields.Float(string="Fine Weight", compute="_compute_fine", store=True, digits=(12, 4))
    # Price
    rate = fields.Monetary(string="Rate Used", readonly=True, copy=False)
    margin = fields.Float(digits=(5, 2), compute="_compute_margin", store=True, readonly=False, groups="scidecs_gold.group_gold_manager",
                          tracking=True)
    metal_value = fields.Monetary(string="Value at Full Rate", compute="_compute_metal_value", store=True)
    base_price = fields.Monetary(string="Price Before Bargaining", compute="_compute_metal_value", store=True)
    price = fields.Monetary(string="Price", compute="_compute_price", store=True)
    date_bought = fields.Date(readonly=True, copy=False)
    hold_until = fields.Date(string="Keep Until", readonly=True, copy=False)
    claim = fields.Boolean(string="On Hold", readonly=True, copy=False, tracking=True, help="Someone claims this item. It can't be moved or melted.")
    # Result, written when the metal is sold
    settled = fields.Boolean(string="Result Known", readonly=True, copy=False)
    settled_date = fields.Date(string="Sold On", readonly=True, copy=False)
    got_fine = fields.Float(string="Fine Weight Paid For", readonly=True, copy=False, digits=(12, 4))
    recovery = fields.Float(string="Recovery %", readonly=True, copy=False, digits=(6, 2), **compat.aggregator("avg"))
    sale_amount = fields.Monetary(string="Sold For", readonly=True, copy=False, groups="scidecs_gold.group_gold_manager")
    part_margin = fields.Monetary(string="From Buying Margin", readonly=True, copy=False, groups="scidecs_gold.group_gold_manager")
    part_purity = fields.Monetary(string="From Purity and Weight", readonly=True, copy=False, groups="scidecs_gold.group_gold_manager")
    part_rate = fields.Monetary(string="From Rate Change", readonly=True, copy=False, groups="scidecs_gold.group_gold_manager")
    part_cost = fields.Monetary(string="Costs", readonly=True, copy=False, groups="scidecs_gold.group_gold_manager")
    profit = fields.Monetary(readonly=True, copy=False, groups="scidecs_gold.group_gold_manager")
    log_ids = fields.One2many("gold.log", "item_id", string="Path", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.item") or "New"
            deal = self.env["gold.deal"].browse(vals.get("deal_id"))
            loan = self.env["gold.loan"].browse(vals.get("loan_id"))
            owner = deal or loan
            if owner:
                if owner.state != "draft":
                    raise UserError(self.env._("Items can be added only while %s is being checked.", owner.name))
                vals.update(branch_id=owner.branch_id.id, company_id=owner.company_id.id)
        return super().create(vals_list)

    LOCKED = {"gross", "stone", "other_less", "purity", "metal", "margin", "kind_id", "pieces", "deal_id", "loan_id", "image", "scale_image"}

    def write(self, vals):
        if self.LOCKED & set(vals) and not self.env.context.get("gold_system"):
            for rec in self:
                owner = rec.deal_id or rec.loan_id
                if rec.state != "draft" or owner and owner.state != "draft":
                    raise UserError(self.env._("%s can't be changed any more. Take the offer back first.", rec.name))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" or (rec.deal_id or rec.loan_id).state not in (False, "draft") for rec in self):
            raise UserError(self.env._("Only an item that is still being checked can be deleted."))
        return super().unlink()

    @api.depends("deal_id.customer_id", "deal_id.appraiser_id", "loan_id.customer_id", "loan_id.appraiser_id")
    def _compute_owner(self):
        for rec in self:
            owner = rec.deal_id or rec.loan_id
            rec.customer_id, rec.appraiser_id = owner.customer_id, owner.appraiser_id

    @api.depends("gross", "stone", "other_less")
    def _compute_net(self):
        for rec in self:
            rec.net = rec.gross - rec.stone - rec.other_less

    @api.depends("test_ids.purity", "test_ids.final")
    def _compute_purity(self):
        for rec in self:
            tests = rec.test_ids
            chosen = tests.filtered("final")[-1:] or tests[-1:]
            rec.purity = chosen.purity if chosen else rec.purity

    @api.depends("test_ids.purity", "test_ids.final", "test_ids.method", "test_ids.machine")
    def _compute_test_gap(self):
        for rec in self:
            values = rec.test_ids.mapped("purity")
            chosen = rec.test_ids.filtered("final")[-1:] or rec.test_ids[-1:]
            rec.test_gap = max(values) - min(values) if values else 0.0
            rec.method, rec.machine = chosen.method, chosen.machine

    @api.depends("net", "purity")
    def _compute_fine(self):
        for rec in self:
            rec.fine = rec.net * rec.purity / 100

    @api.depends("purity", "metal", "company_id")
    def _compute_margin(self):
        for rec in self:
            rec.margin = self.env["gold.band"]._margin(rec.metal, rec.purity, rec.company_id)

    @api.depends("fine", "rate", "margin")
    def _compute_metal_value(self):
        for rec in self:
            rec.metal_value = rec.fine * rec.rate
            rec.base_price = rec.metal_value * (1 - rec.margin / 100)

    @api.depends("base_price", "deal_id.adjust", "deal_id.fee_percent", "deal_id.item_ids.base_price", "deal_id.item_ids.state")
    def _compute_price(self):
        """Share the fee and the bargaining over the items by value. The last item takes the rounding."""
        for rec in self.filtered(lambda r: not r.deal_id):
            rec.price = rec.base_price
        for deal in self.deal_id:
            items = deal.item_ids.filtered(lambda i: i.state != "returned")
            for item in (self & deal.item_ids) - items:
                item.price = 0.0
            total = sum(items.mapped("base_price"))
            final = deal.currency_id.round(total * (1 - deal.fee_percent / 100) + deal.adjust)
            left = final
            for item in items:
                share = left if item == items[-1] else deal.currency_id.round(final * item.base_price / total if total else 0.0)
                left -= share
                item.price = share
            for item in self.filtered(lambda i: i.deal_id == deal) - deal.item_ids:
                item.price = item.base_price

    @api.constrains("gross", "stone", "other_less", "purity", "pieces")
    def _check_numbers(self):
        for rec in self:
            if min(rec.gross, rec.stone, rec.other_less) < 0 or rec.net < -1e-6:
                raise ValidationError(self.env._("The deductions of %s are more than its weight.", rec.name))
            if not 0 <= rec.purity <= 100 or rec.pieces < 1:
                raise ValidationError(self.env._("Check the purity (0 to 100%%) and the number of pieces of %s.", rec.name))

    def _need_complete(self, branch):
        """What must be known of an item before money is discussed."""
        for rec in self:
            if not rec.image:
                raise UserError(self.env._("Take a photo of %(item)s (%(kind)s) first.", item=rec.name, kind=rec.kind_id.name))
            if rec.net <= 0 or rec.purity <= 0:
                raise UserError(self.env._("Weigh and test %(item)s (%(kind)s) first.", item=rec.name, kind=rec.kind_id.name))
            if not rec.test_ids:
                raise UserError(self.env._("Write down at least one purity test for %s.", rec.name))
            if branch.max_gap and rec.test_gap > branch.max_gap + 1e-6 and len(rec.test_ids.user_id) < 2:
                raise UserError(self.env._("The tests of %(item)s differ by %(gap).2f points. A second person must test it.",
                                           item=rec.name, gap=rec.test_gap))

    def _need_free(self):
        day = compat.today(self)
        for rec in self:
            if rec.claim:
                raise UserError(self.env._("%s is on hold because of a claim.", rec.name))
            if rec.state != "held":
                raise UserError(self.env._("%(item)s is not in the safe: %(state)s.", item=rec.name,
                                           state=dict(self._fields["state"]._description_selection(self.env))[rec.state]))
            if rec.hold_until and rec.hold_until > day:
                raise UserError(self.env._("%(item)s must be kept until %(day)s.", item=rec.name, day=rec.hold_until))

    def _barcode(self):
        """Drawn here, because Odoo's own barcode needs a drawing package that some servers lack."""
        return code128.picture(self.name)

    def _go(self, state, note, **vals):
        """Change the state and write the step into the item's path."""
        self.env["gold.log"].sudo().create([{
            "item_id": rec.id, "note": note, "weight": rec.gross, "branch_id": (vals.get("branch_id") or rec.branch_id.id),
            "company_id": rec.company_id.id, "user_id": self.env.uid} for rec in self])
        self.sudo().with_context(gold_system=True).write(dict(vals, state=state))

    def action_open(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "gold.item", "res_id": self.id, "view_mode": "form"}


class GoldPhoto(models.Model):
    _name = "gold.photo"
    _description = "Photo"
    _order = "id"

    item_id = fields.Many2one("gold.item", ondelete="cascade", index=True)
    lot_id = fields.Many2one("gold.lot", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    image = fields.Image(max_width=1600, max_height=1600, required=True)
    name = fields.Char(string="What It Shows")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            owner = self.env["gold.item"].browse(vals.get("item_id")) or self.env["gold.lot"].browse(vals.get("lot_id"))
            if owner:
                vals["company_id"] = owner.company_id.id
        return super().create(vals_list)


class GoldTest(models.Model):
    _name = "gold.test"
    _description = "Purity Test"
    _order = "id"

    item_id = fields.Many2one("gold.item", ondelete="cascade", index=True)
    bar_id = fields.Many2one("gold.bar", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    method = fields.Selection(METHODS, required=True, default="xrf")
    by = fields.Selection([("own", "Us"), ("lab", "Laboratory"), ("buyer", "Buyer"), ("referee", "Second Laboratory")], string="Tested By",
                          default="own", required=True)
    purity = fields.Float(string="Purity %", digits=(5, 2), required=True)
    final = fields.Boolean(string="Use This")
    machine = fields.Char(string="Machine or Laboratory")
    user_id = fields.Many2one("res.users", string="Person", default=lambda self: self.env.user, required=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    certificate = fields.Binary(string="Certificate or Reading", attachment=True)
    certificate_name = fields.Char()

    @api.constrains("purity")
    def _check_purity(self):
        if any(not 0 < rec.purity <= 100 for rec in self):
            raise ValidationError(self.env._("A purity is above 0 and at most 100%. 916 gold is 91.60%."))

    def _locked(self):
        for rec in self:
            owner = rec.item_id.deal_id or rec.item_id.loan_id
            if rec.item_id and (rec.item_id.state != "draft" or owner and owner.state != "draft") or rec.bar_id and rec.bar_id.state not in ("new", "ready"):
                raise UserError(self.env._("This test belongs to a finished record and can't be changed."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            owner = self.env["gold.item"].browse(vals.get("item_id")) or self.env["gold.bar"].browse(vals.get("bar_id"))
            if owner:
                vals["company_id"] = owner.company_id.id
        tests = super().create(vals_list)
        tests._locked()
        return tests

    def write(self, vals):
        self._locked()
        return super().write(vals)

    def unlink(self):
        self._locked()
        return super().unlink()


class GoldLog(models.Model):
    _name = "gold.log"
    _description = "Path of an Item"
    _order = "id"

    item_id = fields.Many2one("gold.item", ondelete="cascade", index=True)
    bar_id = fields.Many2one("gold.bar", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", required=True)
    date = fields.Datetime(default=fields.Datetime.now, readonly=True)
    user_id = fields.Many2one("res.users", string="Person", readonly=True)
    branch_id = fields.Many2one("gold.branch", readonly=True)
    note = fields.Char(string="What Happened", readonly=True)
    weight = fields.Float(digits=(12, 3), readonly=True)
