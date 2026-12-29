# -*- coding: utf-8 -*-
import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat

METALS = [("gold", "Gold"), ("silver", "Silver")]


class GoldBranch(models.Model):
    _name = "gold.branch"
    _description = "Gold Branch"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "sequence, name, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    phone = fields.Char()
    address = fields.Text()
    head_office = fields.Boolean(string="Melts Gold", help="Lots are made here. Other branches send their gold in sealed packets.")
    tz = fields.Selection(lambda self: [(t, t) for t in pytz.common_timezones], string="Time Zone", required=True,
                          default=lambda self: self.env.user.tz or "Asia/Kolkata")
    # Rules
    hold_days = fields.Integer(string="Keep Before Melting", default=3, tracking=True,
                               help="Days a bought item stays as it is, so a claim can still be answered.")
    cash_limit = fields.Monetary(string="Cash Limit for a Purchase", default=10000, tracking=True, help="0: no cash at all.")
    approve_above = fields.Monetary(string="Manager Approves Above", tracking=True, help="0: no approval for the amount alone.")
    min_margin = fields.Float(string="Lowest Margin", default=1.0, tracking=True, help="Below this margin a manager must approve.")
    max_gap = fields.Float(string="Tests May Differ By", default=1.0, tracking=True,
                           help="Percent points between two purity tests of one item before a second person must agree.")
    max_loss = fields.Float(string="Melting Loss Needing a Reason", default=1.0, tracking=True, help="Percent of the net weight.")
    quote_minutes = fields.Integer(string="Offer Is Valid For", default=30, help="Minutes the gold rate of an offer stays fixed.")
    kyc_days = fields.Integer(string="ID Check Is Valid For", default=365)
    release_charge = fields.Float(string="Charge if a Released Item Is Not Sold", default=5.0)
    # Loans
    loan_months = fields.Integer(string="Longest Loan (Months)", default=12)
    loan_max_grams = fields.Float(string="Most Ornament Grams per Customer", default=1000)
    loan_max_coin_grams = fields.Float(string="Most Coin Grams per Customer", default=50)
    loan_return_days = fields.Integer(string="Give Gold Back Within (Working Days)", default=7)
    notice_days = fields.Integer(string="Notice Before Auction (Days)", default=14)
    reserve_percent = fields.Float(string="Lowest Auction Price", default=90.0, help="Percent of today's value.")
    reserve_percent_later = fields.Float(string="Lowest Price After Two Failed Auctions", default=85.0)
    # Accounts
    stock_account_id = fields.Many2one("account.account", string="Gold in Stock Account", check_company=True,
                                       domain="[('account_type', 'in', ('asset_current', 'asset_fixed', 'asset_non_current', 'asset_prepayments'))]")
    cost_account_id = fields.Many2one("account.account", string="Cost of Gold Sold Account", check_company=True,
                                      domain="[('account_type', 'in', ('expense', 'expense_direct_cost'))]")
    loan_account_id = fields.Many2one("account.account", string="Gold Loans Account", check_company=True,
                                      domain="[('account_type', '=', 'asset_receivable')]",
                                      help="A receivable account kept for gold loans.")
    interest_account_id = fields.Many2one("account.account", string="Interest Income Account", check_company=True,
                                          domain="[('account_type', 'in', ('income', 'income_other'))]")
    buy_product_id = fields.Many2one("product.product", string="Product on Purchase Bills")
    bar_product_id = fields.Many2one("product.product", string="Product on Bar Invoices", help="Carries the HSN code of a bar.")
    item_product_id = fields.Many2one("product.product", string="Product for Jewellery Sold as It Is")
    sale_tax_ids = fields.Many2many("account.tax", string="Taxes on Sales", check_company=True, domain="[('type_tax_use', '=', 'sale')]",
                                    help="Ask your accountant. The tax on melted gold and on jewellery sold as it is can differ.")

    @api.constrains("cash_limit", "approve_above", "hold_days", "max_gap", "max_loss", "min_margin", "quote_minutes")
    def _check_rules(self):
        for rec in self:
            if min(rec.cash_limit, rec.approve_above, rec.hold_days, rec.max_gap, rec.max_loss, rec.quote_minutes) < 0:
                raise ValidationError(self.env._("The rules of a branch can't be below zero."))

    def _now(self):
        return fields.Datetime.now()

    def _today(self):
        return self._local(self._now()).date()

    def _zone(self):
        return pytz.timezone(self.tz or "UTC") if self else pytz.utc

    def _local(self, moment):
        return pytz.utc.localize(moment).astimezone(self._zone()).replace(tzinfo=None)

    def _offset(self):
        """Minutes the branch is ahead of UTC."""
        now = self._now()
        return round((self._local(now) - now).total_seconds() / 60)

    @api.model
    def _set_up_companies(self):
        """A first branch, buying margins and loan limits for every company, so that the app works at once."""
        for company in self.env["res.company"].sudo().search([]):
            env = self.sudo().with_company(company).with_context(allowed_company_ids=company.ids).env
            if not env["gold.branch"].with_context(active_test=False).search_count([("company_id", "=", company.id)]):
                env["gold.branch"].create({"name": self.env._("Main Branch"), "company_id": company.id, "head_office": True})
            if not env["gold.band"].search_count([("company_id", "=", company.id)]):
                env["gold.band"].create([{"name": name, "purity_from": low, "purity_to": high, "margin": margin, "company_id": company.id}
                                         for name, low, high, margin in (("22K and above", 90.0, 100.0, 3.0), ("18K to 22K", 75.0, 90.0, 4.0),
                                                                         ("Below 18K", 0.0, 75.0, 6.0))])
            if not env["gold.ltv"].search_count([("company_id", "=", company.id)]):
                env["gold.ltv"].create([{"amount_to": top, "percent": percent, "company_id": company.id}
                                        for top, percent in ((250000, 85), (500000, 80), (0, 75))])

    @api.model
    def _default(self):
        return self.search([("company_id", "=", self.env.company.id)], limit=1)

    def _need(self, *names):
        """The accounts a posting needs, or a message that names the missing one."""
        self.ensure_one()
        for name in names:
            if not self.sudo()[name]:
                raise UserError(self.env._("Choose the %(account)s on the branch %(branch)s first.",
                                           account=self._fields[name]._description_string(self.env), branch=self.name))


class GoldRate(models.Model):
    _name = "gold.rate"
    _description = "Gold Rate"
    _order = "at desc, id desc"
    _rec_name = "at"

    at = fields.Datetime(string="From", required=True, default=fields.Datetime.now, index=True)
    metal = fields.Selection(METALS, required=True, default="gold")
    price = fields.Monetary(string="Price per Gram, Pure", required=True, help="For one gram of 100% pure metal, without tax.")
    source = fields.Char(help="Where the rate comes from, for example your association.")
    closing = fields.Boolean(string="Closing Price", help="Used for the 30-day average that values pledges.")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    user_id = fields.Many2one("res.users", string="Entered By", default=lambda self: self.env.user, readonly=True)

    @api.constrains("price")
    def _check_price(self):
        if any(rec.price <= 0 for rec in self):
            raise ValidationError(self.env._("Enter a price above zero."))

    @api.model
    def _current(self, metal, company, at=None):
        return self.search([("metal", "=", metal), ("company_id", "=", company.id), ("at", "<=", at or fields.Datetime.now())], limit=1)


class GoldBand(models.Model):
    _name = "gold.band"
    _description = "Buying Margin by Purity"
    _order = "metal, purity_from desc"

    name = fields.Char(required=True)
    metal = fields.Selection(METALS, required=True, default="gold")
    purity_from = fields.Float(string="Purity From", digits=(5, 2), required=True)
    purity_to = fields.Float(string="Purity To", digits=(5, 2), required=True, default=100)
    margin = fields.Float(string="Margin", digits=(5, 2), help="Percent taken off the gold rate when you buy.")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)

    @api.constrains("purity_from", "purity_to", "metal", "company_id", "margin")
    def _check_band(self):
        for rec in self:
            if not 0 <= rec.purity_from < rec.purity_to <= 100 or not 0 <= rec.margin < 100:
                raise ValidationError(self.env._("Purity goes from 0 to 100, and the margin must be below 100."))
            if self.search_count([("id", "!=", rec.id), ("metal", "=", rec.metal), ("company_id", "=", rec.company_id.id),
                                  ("purity_from", "<", rec.purity_to), ("purity_to", ">", rec.purity_from)]):
                raise ValidationError(self.env._("%s overlaps another purity band.", rec.name))

    @api.model
    def _margin(self, metal, purity, company):
        """The band is [from, to), and the top band includes 100."""
        band = self.search([("metal", "=", metal), ("company_id", "=", company.id), ("purity_from", "<=", purity)],
                           order="purity_from desc", limit=1)
        return band.margin if band and (purity < band.purity_to or band.purity_to >= 100) else 0.0
