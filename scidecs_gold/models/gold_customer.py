# -*- coding: utf-8 -*-
import re
from datetime import timedelta
from urllib.parse import quote

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat

ID_KINDS = [("aadhaar", "Aadhaar"), ("pan", "PAN"), ("passport", "Passport"), ("voter", "Voter ID"), ("licence", "Driving Licence"),
            ("other", "Other")]


def digits(text):
    return re.sub(r"\D", "", text or "")


class GoldCustomer(models.Model):
    _name = "gold.customer"
    _description = "Gold Customer"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name, id"

    name = fields.Char(required=True, tracking=True)
    phone = fields.Char(required=True, index=True)
    phone_key = fields.Char(compute="_compute_keys", store=True, index=True)
    email = fields.Char()
    address = fields.Text()
    birthday = fields.Date(string="Date of Birth")
    photo = fields.Image(max_width=512, max_height=512, help="Taken at the counter.")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    branch_id = fields.Many2one("gold.branch", default=lambda self: self.env["gold.branch"]._default())
    partner_id = fields.Many2one("res.partner", string="Contact", readonly=True, copy=False)
    active = fields.Boolean(default=True)
    note = fields.Text(string="Notes")
    # Identity
    id_kind = fields.Selection(ID_KINDS, string="Kind of ID", default="aadhaar", required=True)
    id_number = fields.Char(string="ID Number", copy=False)
    id_key = fields.Char(compute="_compute_keys", store=True, index=True)
    id_masked = fields.Char(string="ID Ends With", compute="_compute_keys", store=True)
    id_front = fields.Image(string="ID Front", max_width=1600, max_height=1600, copy=False)
    id_back = fields.Image(string="ID Back", max_width=1600, max_height=1600, copy=False)
    pan = fields.Char(string="PAN", copy=False)
    address_ok = fields.Boolean(string="Address Proof Seen", copy=False)
    family_name = fields.Char(string="Family Member")
    family_phone = fields.Char(string="Family Member's Phone")
    family_ok = fields.Boolean(string="Check Call Made", copy=False, help="The family member knows of the sale.")
    bank_name = fields.Char(string="Name on Bank Account")
    bank_number = fields.Char(string="Bank Account", copy=False)
    bank_ifsc = fields.Char(string="IFSC")
    kyc_state = fields.Selection([("open", "Not Checked"), ("done", "Checked"), ("old", "Check Again")], string="ID Check",
                                 compute="_compute_kyc_state", search="_search_kyc_state")
    kyc_date = fields.Date(string="Checked On", readonly=True, copy=False, tracking=True)
    kyc_user_id = fields.Many2one("res.users", string="Checked By", readonly=True, copy=False)
    blocked = fields.Boolean(readonly=True, copy=False, tracking=True)
    blocked_reason = fields.Char(copy=False, groups="scidecs_gold.group_gold_manager")
    twin_note = fields.Char(string="Same Details Elsewhere", compute="_compute_twin_note")
    # Links
    deal_ids = fields.One2many("gold.deal", "customer_id", string="Deals")
    loan_ids = fields.One2many("gold.loan", "customer_id", string="Loans")
    deal_count = fields.Integer(compute="_compute_counts")
    loan_count = fields.Integer(compute="_compute_counts")
    recent_fine = fields.Float(string="Fine Grams in 90 Days", compute="_compute_counts", digits=(12, 3))

    @api.depends("phone", "id_number", "id_kind")
    def _compute_keys(self):
        for rec in self:
            rec.phone_key = digits(rec.phone)[-10:]
            number = re.sub(r"[^0-9A-Za-z]", "", rec.id_number or "").upper()
            rec.id_key = "%s:%s" % (rec.id_kind, number) if number else False
            rec.id_masked = number[-4:] if number else False

    @api.depends("kyc_date", "branch_id.kyc_days")
    def _compute_kyc_state(self):
        for rec in self:
            days = rec.branch_id.kyc_days or 365
            rec.kyc_state = "open" if not rec.kyc_date else (
                "old" if rec.kyc_date + timedelta(days=days) < compat.today(rec) else "done")

    def _search_kyc_state(self, operator, value):
        values = value if isinstance(value, (list, tuple, set)) or hasattr(value, "__iter__") and not isinstance(value, str) else [value]
        match = self.search([]).filtered(lambda c: c.kyc_state in list(values))
        return [("id", "in" if operator in ("=", "in") else "not in", match.ids)]

    @api.depends("phone_key", "id_key", "bank_number")
    def _compute_twin_note(self):
        """Tell the counter when the phone, ID or bank account is already on another customer."""
        for rec in self:
            notes = []
            for field, label in (("phone_key", self.env._("phone")), ("id_key", self.env._("ID")), ("bank_number", self.env._("bank account"))):
                if rec[field]:
                    twin = self.with_context(active_test=False).search(
                        [(field, "=", rec[field]), ("company_id", "=", rec.company_id.id), ("id", "!=", rec._origin.id or 0)], limit=1)
                    if twin:
                        text = self.env._("Same %(what)s as %(name)s", what=label, name=twin.name)
                        notes.append(text + (self.env._(" (blocked)") if twin.blocked else ""))
            rec.twin_note = ". ".join(notes) or False

    @api.depends("deal_ids.state", "loan_ids")
    def _compute_counts(self):
        since = compat.today(self) - timedelta(days=90)
        for rec in self:
            bought = rec.deal_ids.filtered(lambda d: d.state == "bought")
            rec.deal_count, rec.loan_count = len(rec.deal_ids), len(rec.loan_ids)
            rec.recent_fine = sum(bought.filtered(lambda d: d.date_bought and d.date_bought >= since).mapped("fine"))

    @api.constrains("birthday")
    def _check_age(self):
        for rec in self:
            if rec.birthday and rec.birthday > compat.today(rec):
                raise ValidationError(self.env._("The date of birth is in the future."))

    @api.constrains("pan", "id_kind", "id_number")
    def _check_numbers(self):
        for rec in self:
            pan = rec.pan or (rec.id_kind == "pan" and rec.id_number)
            if pan and not re.fullmatch(r"[A-Za-z]{5}\d{4}[A-Za-z]", pan.strip()):
                raise ValidationError(self.env._("A PAN has five letters, four digits and one letter."))
            if rec.id_kind == "aadhaar" and rec.id_number and len(digits(rec.id_number)) not in (4, 12):
                raise ValidationError(self.env._("Enter the 12 digits of the Aadhaar, or only the last 4."))

    def write(self, vals):
        res = super().write(vals)
        if {"id_number", "id_kind", "id_front", "name", "birthday"} & set(vals) and not self.env.context.get("gold_kyc"):
            self.filtered("kyc_date").with_context(gold_kyc=True).write({"kyc_date": False, "kyc_user_id": False})
        if {"name", "phone", "email"} & set(vals):
            for rec in self.filtered("partner_id"):
                rec.partner_id.sudo().write({"name": rec.name, "phone": rec.phone, "email": rec.email})
        return res

    def _age(self):
        self.ensure_one()
        if not self.birthday:
            return None
        day = compat.today(self)
        return day.year - self.birthday.year - ((day.month, day.day) < (self.birthday.month, self.birthday.day))

    def action_kyc_done(self):
        for rec in self:
            missing = [label for ok, label in (
                (rec.id_number, self.env._("ID number")), (rec.id_front, self.env._("picture of the ID")),
                (rec.photo, self.env._("photo of the customer")), (rec.birthday, self.env._("date of birth")),
                (rec.address_ok, self.env._("address proof")), (rec.family_ok, self.env._("check call to the family"))) if not ok]
            if missing:
                raise UserError(self.env._("Still missing: %s.", ", ".join(missing)))
            if rec._age() < 18:
                raise UserError(self.env._("%s is under 18 and can't sell or pledge gold.", rec.name))
            if rec.blocked:
                raise UserError(self.env._("%s is blocked. Ask a manager.", rec.name))
            rec.with_context(gold_kyc=True).write({"kyc_date": compat.today(rec), "kyc_user_id": self.env.uid})

    def _need_manager(self):
        if not self.env.su and not self.env.user.has_group("scidecs_gold.group_gold_manager"):
            raise UserError(self.env._("Only a manager can do this."))

    def action_block(self):
        self._need_manager()
        if any(not rec.blocked_reason for rec in self):
            raise UserError(self.env._("Write the reason first."))
        self.write({"blocked": True})

    def action_unblock(self):
        self._need_manager()
        self.write({"blocked": False})

    def _partner(self):
        self.ensure_one()
        if not self.partner_id:
            self.sudo().partner_id = self.env["res.partner"].sudo().create(
                {"name": self.name, "phone": self.phone, "email": self.email, "company_id": self.company_id.id})
        return self.partner_id

    def _ready(self):
        """Raise unless the customer may sell or pledge today."""
        self.ensure_one()
        if self.blocked:
            raise UserError(self.env._("%s is blocked. Ask a manager.", self.name))
        if self.kyc_state != "done":
            raise UserError(self.env._("Finish the ID check of %s first.", self.name))

    def _open(self, model, name, domain, **ctx):
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "list,form", "domain": domain, "context": ctx}

    def action_deals(self):
        self.ensure_one()
        return self._open("gold.deal", self.env._("Deals"), [("customer_id", "=", self.id)], default_customer_id=self.id)

    def action_loans(self):
        self.ensure_one()
        return self._open("gold.loan", self.env._("Loans"), [("customer_id", "=", self.id)], default_customer_id=self.id)

    def action_new_deal(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "gold.deal", "view_mode": "form",
                "context": {"default_customer_id": self.id, "default_branch_id": self.branch_id.id}}


class GoldSource(models.Model):
    _name = "gold.source"
    _description = "Enquiry Source"
    _order = "name"

    name = fields.Char(required=True, translate=True)


class GoldLead(models.Model):
    _name = "gold.lead"
    _description = "Gold Enquiry"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "visit_at, id desc"

    name = fields.Char(required=True)
    phone = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", required=True, default=lambda self: self.env["gold.branch"]._default())
    source_id = fields.Many2one("gold.source")
    referrer_id = fields.Many2one("gold.customer", string="Referred By")
    want = fields.Selection([("sell", "Sell"), ("release", "Release and Sell"), ("loan", "Gold Loan")], required=True, default="sell")
    grams = fields.Float(string="About How Many Grams", digits=(12, 3))
    purity = fields.Float(string="Purity They Say", digits=(5, 2), default=91.6)
    lender = fields.Char(string="Pledged With")
    lender_amount = fields.Monetary(string="Amount to Close the Loan")
    guide_price = fields.Monetary(string="Guide Price", compute="_compute_guide_price",
                                  help="Today's rate after your margin. Not an offer: the price is fixed only after testing.")
    home_visit = fields.Boolean()
    address = fields.Text()
    visit_at = fields.Datetime(string="Visit", tracking=True)
    next_call = fields.Date(string="Call Again On")
    user_id = fields.Many2one("res.users", string="Handled By", default=lambda self: self.env.user, tracking=True)
    second_user_id = fields.Many2one("res.users", string="Second Person", help="A home visit is made by two people.")
    state = fields.Selection([("new", "New"), ("visit", "Visit Fixed"), ("won", "Came In"), ("lost", "Lost")], default="new", required=True,
                             tracking=True, group_expand="_all_states")
    lost_reason = fields.Char(tracking=True)
    customer_id = fields.Many2one("gold.customer", readonly=True, copy=False)
    deal_id = fields.Many2one("gold.deal", readonly=True, copy=False)
    note = fields.Text(string="Notes")
    whatsapp_url = fields.Char(compute="_compute_whatsapp_url")

    @api.model
    def _all_states(self, *args):
        return [key for key, label in self._fields["state"].selection]

    @api.depends("grams", "purity", "company_id")
    def _compute_guide_price(self):
        for rec in self:
            rate = self.env["gold.rate"]._current("gold", rec.company_id)
            margin = self.env["gold.band"].sudo()._margin("gold", rec.purity, rec.company_id)
            rec.guide_price = rec.grams * rec.purity / 100 * rate.price * (1 - margin / 100)

    @api.depends("phone", "name", "visit_at", "branch_id")
    def _compute_whatsapp_url(self):
        for rec in self:
            number = digits(rec.phone)
            number = "91" + number if len(number) == 10 else number
            text = self.env._("Hello %(name)s, thank you for contacting %(branch)s.", name=rec.name or "", branch=rec.branch_id.name or "")
            if rec.visit_at:
                text += " " + self.env._("Your visit is on %s.", rec.branch_id._local(rec.visit_at).strftime("%d %b %Y, %H:%M"))
            text += " " + self.env._("Please bring a photo ID, address proof and the purchase bill if you have it.")
            rec.whatsapp_url = "https://wa.me/%s?text=%s" % (number, quote(text)) if number else False

    @api.constrains("home_visit", "user_id", "second_user_id")
    def _check_two_people(self):
        for rec in self:
            if rec.home_visit and rec.second_user_id and rec.second_user_id == rec.user_id:
                raise ValidationError(self.env._("Choose two different people for a home visit."))

    def action_visit(self):
        for rec in self:
            if not rec.visit_at:
                raise UserError(self.env._("Choose the day and time of the visit."))
            if rec.home_visit and not (rec.address and rec.second_user_id):
                raise UserError(self.env._("A home visit needs the address and a second person."))
            rec.state = "visit"

    def action_lost(self):
        if any(not rec.lost_reason for rec in self):
            raise UserError(self.env._("Write why the customer didn't come."))
        self.write({"state": "lost"})

    def action_reopen(self):
        self.filtered(lambda r: not r.deal_id).write({"state": "new"})

    def action_whatsapp(self):
        self.ensure_one()
        return {"type": "ir.actions.act_url", "url": self.whatsapp_url, "target": "new"}

    def action_arrived(self):
        """Find or make the customer, then open the deal or the loan."""
        self.ensure_one()
        Customer = self.env["gold.customer"]
        if not self.customer_id:
            key = digits(self.phone)[-10:]
            self.customer_id = (key and Customer.search([("phone_key", "=", key), ("company_id", "=", self.company_id.id)], limit=1)) or \
                Customer.create({"name": self.name, "phone": self.phone, "address": self.address, "branch_id": self.branch_id.id,
                                 "company_id": self.company_id.id})
        self.state = "won"
        action = {"type": "ir.actions.act_window", "view_mode": "form", "context": {
            "default_customer_id": self.customer_id.id, "default_branch_id": self.branch_id.id}}
        if self.want == "loan":
            return dict(action, res_model="gold.loan")
        if not self.deal_id:
            self.deal_id = self.env["gold.deal"].create({
                "customer_id": self.customer_id.id, "branch_id": self.branch_id.id, "lead_id": self.id,
                "kind": "release" if self.want == "release" else "buy", "lender": self.lender, "release_amount": self.lender_amount})
        return dict(action, res_model="gold.deal", res_id=self.deal_id.id)
