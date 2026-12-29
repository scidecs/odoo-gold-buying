# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat


class GoldLtv(models.Model):
    _name = "gold.ltv"
    _description = "Loan Limit"
    _order = "amount_to, id"

    amount_to = fields.Monetary(string="Loans Up To", help="0: any higher amount.")
    percent = fields.Float(string="Most of the Value %", digits=(5, 2), required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")

    @api.constrains("percent", "amount_to")
    def _check_percent(self):
        if any(not 0 < rec.percent <= 100 or rec.amount_to < 0 for rec in self):
            raise ValidationError(self.env._("A loan limit is above 0 and at most 100% of the value."))

    @api.model
    def _percent(self, amount, company):
        rows = self.search([("company_id", "=", company.id)])
        for row in rows.filtered("amount_to"):
            if amount <= row.amount_to:
                return row.percent
        return rows.filtered(lambda r: not r.amount_to)[:1].percent or (rows[-1:].percent if rows else 75.0)


class GoldRate(models.Model):
    _inherit = "gold.rate"

    @api.model
    def _pledge_price(self, metal, company):
        """The lower of the last closing price and the average of 30 days of closing prices, for pure metal."""
        now = fields.Datetime.now()
        rows = self.search([("metal", "=", metal), ("company_id", "=", company.id), ("closing", "=", True), ("at", "<=", now),
                            ("at", ">=", now - timedelta(days=30))])
        if rows:
            return min(rows[0].price, sum(rows.mapped("price")) / len(rows))
        return self._current(metal, company).price


class GoldLoan(models.Model):
    _name = "gold.loan"
    _description = "Gold Loan"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Loan Number", readonly=True, copy=False, default="New")
    customer_id = fields.Many2one("gold.customer", required=True, tracking=True, index=True)
    kyc_state = fields.Selection(related="customer_id.kyc_state", string="ID Check")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    branch_id = fields.Many2one("gold.branch", required=True, default=lambda self: self.env["gold.branch"]._default())
    appraiser_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user)
    state = fields.Selection([("draft", "Checking"), ("open", "Running"), ("notice", "Auction Notice Sent"), ("closed", "Paid, Gold to Collect"),
                              ("released", "Gold Given Back"), ("auctioned", "Auctioned"), ("refused", "Not Given")], default="draft", required=True,
                             copy=False, tracking=True)
    item_ids = fields.One2many("gold.item", "loan_id", string="Items")
    declared = fields.Boolean(string="Declaration Signed", copy=False, tracking=True, help="The customer signed that the gold is theirs.")
    signature = fields.Image(max_width=800, max_height=400, copy=False)
    proof_file = fields.Binary(string="Paper", attachment=True, copy=False)
    proof_name = fields.Char()
    purpose = fields.Char(string="Purpose of the Loan")
    gross = fields.Float(string="Gross Weight", compute="_compute_value", store=True, digits=(12, 3))
    net = fields.Float(string="Net Weight", compute="_compute_value", store=True, digits=(12, 3))
    value = fields.Monetary(string="Value of the Gold", compute="_compute_value", store=True, help="Without stones and making charges.")
    amount = fields.Monetary(string="Loan", tracking=True)
    interest_rate = fields.Float(string="Interest % per Month", digits=(5, 3), default=1.0, tracking=True)
    scheme = fields.Selection([("monthly", "Interest Every Month"), ("bullet", "Everything at the End")], default="monthly", required=True)
    months = fields.Integer(default=6, required=True)
    limit_percent = fields.Float(string="Limit %", compute="_compute_limit", digits=(5, 2))
    limit_amount = fields.Monetary(string="Most You Can Lend", compute="_compute_limit")
    date = fields.Date(string="Given On", readonly=True, copy=False)
    due_date = fields.Date(string="Due On", readonly=True, copy=False, tracking=True, index=True)
    renewals = fields.Integer(readonly=True, copy=False)
    principal = fields.Monetary(string="Loan Left", readonly=True, copy=False)
    carried = fields.Monetary(string="Interest Counted", readonly=True, copy=False)
    counted_to = fields.Date(readonly=True, copy=False)
    interest_now = fields.Monetary(string="Interest Due Today", compute="_compute_owed")
    owed = fields.Monetary(string="To Pay Today", compute="_compute_owed")
    value_now = fields.Monetary(string="Value Today", compute="_compute_owed")
    ltv_now = fields.Float(string="Loan Against Value %", compute="_compute_owed", digits=(6, 2))
    risk = fields.Selection([("ok", "Good"), ("due", "Due Soon"), ("late", "Late"), ("high", "Above the Limit")], compute="_compute_owed",
                            string="Health")
    money_ids = fields.One2many("gold.money", "loan_id", string="Payments")
    closed_date = fields.Date(string="Fully Paid On", readonly=True, copy=False)
    return_by = fields.Date(string="Give Back By", readonly=True, copy=False)
    collector = fields.Char(string="Collected By", copy=False, help="Fill in when someone else collects, for example a legal heir.")
    collector_proof = fields.Binary(string="Collector's Papers", attachment=True, copy=False)
    collector_proof_name = fields.Char()
    receipt_lost = fields.Boolean(string="Loan Receipt Lost", copy=False, help="The customer signed for a lost receipt.")
    return_ok = fields.Boolean(string="Checked With the Customer", copy=False, help="Weight and purity agree with the certificate.")
    released_date = fields.Date(string="Given Back On", readonly=True, copy=False)
    notice_date = fields.Date(readonly=True, copy=False, tracking=True)
    auction_from = fields.Date(string="Auction Not Before", readonly=True, copy=False)
    auction_tries = fields.Integer(string="Failed Auctions", readonly=True, copy=False)
    reserve = fields.Monetary(string="Lowest Auction Price", compute="_compute_owed")
    auction_buyer_id = fields.Many2one("res.partner", string="Auction Buyer", copy=False)
    auction_amount = fields.Monetary(string="Auction Price", copy=False)
    auction_cost = fields.Monetary(string="Auction Costs", copy=False)
    surplus = fields.Monetary(string="To Give Back to the Customer", readonly=True, copy=False)
    note = fields.Text(string="Notes")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("gold.loan") or "New"
            branch = self.env["gold.branch"].browse(vals.get("branch_id"))
            if branch:
                vals["company_id"] = branch.company_id.id
        return super().create(vals_list)

    LOCKED = {"customer_id", "branch_id", "amount", "interest_rate", "scheme", "months", "company_id"}

    def write(self, vals):
        if self.LOCKED & set(vals) and any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("The terms of a running loan can't be changed. Renew it or add to it."))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != "draft" or rec.item_ids for rec in self):
            raise UserError(self.env._("A loan with items is kept."))
        return super().unlink()

    @api.depends("item_ids.metal_value", "item_ids.gross", "item_ids.net")
    def _compute_value(self):
        for rec in self:
            rec.gross, rec.net, rec.value = (sum(rec.item_ids.mapped(f)) for f in ("gross", "net", "metal_value"))

    def _others(self):
        """What the customer already owes on other running loans."""
        self.ensure_one()
        rows = self.search([("customer_id", "=", self.customer_id.id), ("state", "in", ("open", "notice")), ("id", "!=", self._origin.id or 0)])
        return sum(rows.mapped("principal"))

    def _grown(self, amount):
        """What a loan is at its end. When everything is paid at the end, the limit must hold for that amount."""
        return amount * (1 + self.interest_rate / 100 * self.months) if self.scheme == "bullet" else amount

    @api.depends("value", "amount", "scheme", "months", "interest_rate", "customer_id")
    def _compute_limit(self):
        Ltv = self.env["gold.ltv"]
        for rec in self:
            others, best = rec._others() if rec.customer_id else 0.0, 0.0
            steps = Ltv.search([("company_id", "=", rec.company_id.id)])
            for step in steps or [None]:
                most = rec.value * (step.percent if step else 75.0) / 100 / rec._grown(1.0)
                if step and step.amount_to:
                    most = min(most, max(step.amount_to - others, 0.0))
                best = max(best, most)
            rec.limit_percent = Ltv._percent(rec.amount + others, rec.company_id)
            rec.limit_amount = rec.currency_id.round(best) if rec.currency_id else best

    def _interest_since(self, day):
        self.ensure_one()
        if not self.counted_to or day <= self.counted_to:
            return 0.0
        return self.principal * self.interest_rate * 12 / 100 * (day - self.counted_to).days / 365

    @api.depends("principal", "carried", "counted_to", "due_date", "state")
    def _compute_owed(self):
        Rate, Ltv = self.env["gold.rate"], self.env["gold.ltv"]
        for rec in self:
            day = rec.branch_id._today()
            running = rec.state in ("open", "notice")
            rec.interest_now = rec.currency_id.round(rec.carried + rec._interest_since(day)) if running else 0.0
            rec.owed = rec.principal + rec.interest_now if running else 0.0
            rec.value_now = sum(i.fine * Rate._pledge_price(i.metal, rec.company_id) for i in rec.item_ids)
            rec.ltv_now = rec.owed / rec.value_now * 100 if rec.value_now else 0.0
            percent = rec.branch_id.reserve_percent_later if rec.auction_tries >= 2 else rec.branch_id.reserve_percent
            rec.reserve = rec.value_now * percent / 100
            rec.risk = False if not running else "late" if rec.due_date and rec.due_date < day else \
                "high" if rec.ltv_now > Ltv._percent(rec.principal, rec.company_id) + 1e-6 else \
                "due" if rec.due_date and rec.due_date <= day + timedelta(days=7) else "ok"

    @api.constrains("months", "interest_rate", "amount", "branch_id")
    def _check_terms(self):
        for rec in self:
            if rec.months < 1 or rec.interest_rate < 0 or rec.amount < 0:
                raise ValidationError(self.env._("Check the amount, the months and the interest."))
            if rec.branch_id.loan_months and rec.months > rec.branch_id.loan_months:
                raise ValidationError(self.env._("A loan runs for at most %s months.", rec.branch_id.loan_months))

    def _count_interest(self):
        """Count the interest up to today before anything changes."""
        for rec in self.sudo():
            day = rec.branch_id._today()
            rec.write({"carried": rec.carried + rec._interest_since(day), "counted_to": day})

    def _set_value(self):
        for rec in self:
            for item in rec.item_ids:
                price = self.env["gold.rate"]._pledge_price(item.metal, rec.company_id)
                if not price:
                    raise UserError(self.env._("Enter today's %s rate first.", item.metal))
                item.with_context(gold_system=True).write({"rate": price})

    def action_value(self):
        self.filtered(lambda r: r.state == "draft")._set_value()

    def _check_weight(self):
        """Limits for all gold a customer has pledged with you."""
        for rec in self:
            items = rec.item_ids | self.env["gold.item"].search([("customer_id", "=", rec.customer_id.id), ("state", "=", "pledged"), ("metal", "=", "gold")])
            items = items.filtered(lambda i: i.metal == "gold")
            coins = items.filtered("kind_id.coin")
            branch = rec.branch_id
            for some, most, label in ((items - coins, branch.loan_max_grams, self.env._("ornaments")), (coins, branch.loan_max_coin_grams, self.env._("coins"))):
                if most and sum(some.mapped("gross")) > most + 1e-6:
                    raise UserError(self.env._("The customer would have pledged more than %(most)s g of %(what)s.", most=most, what=label))

    def action_lend(self):
        """Check everything, then hand over the money."""
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("This loan is already given."))
        self.customer_id._ready()
        if not self.item_ids:
            raise UserError(self.env._("Add the items first."))
        bars = self.item_ids.filtered("kind_id.bar")
        if bars:
            raise UserError(self.env._("Bars and bullion can't be pledged: %s.", ", ".join(bars.mapped("name"))))
        if not self.declared:
            raise UserError(self.env._("The customer must sign the declaration first."))
        self.item_ids._need_complete(self.branch_id)
        self._check_weight()
        self._set_value()
        if self.amount <= 0 or self.currency_id.compare_amounts(self.amount, self.limit_amount) > 0:
            raise UserError(self.env._("You can lend at most %s against these items.", self.branch_id._money(self.limit_amount)))
        self.branch_id._need("loan_account_id", "interest_account_id")
        return self.env["gold.pay"]._open(loan=self)

    def _given(self):
        for rec in self.sudo():
            day = rec.branch_id._today()
            rec.write({"state": "open", "date": day, "counted_to": day, "principal": rec.amount, "due_date": day + relativedelta(months=rec.months)})
            rec.item_ids._go("pledged", self.env._("Pledged with %s", rec.name))

    def _received(self, amount):
        """Interest is paid first, then the loan. Returns the interest part."""
        self.ensure_one()
        self._count_interest()
        loan, cur = self.sudo(), self.currency_id
        interest = min(amount, cur.round(loan.carried))
        left = loan.principal - (amount - interest)
        if cur.compare_amounts(left, 0) < 0:
            raise UserError(self.env._("The customer owes only %s.", self.branch_id._money(self.owed)))
        loan.write({"carried": loan.carried - interest if cur.compare_amounts(loan.carried, interest) else 0.0, "principal": cur.round(left)})
        if interest:
            self.branch_id._entry(self.customer_id._partner(), self.env._("%s: interest", self.name),
                                  [(self.branch_id.sudo().loan_account_id, interest, 0.0), (self.branch_id.sudo().interest_account_id, 0.0, interest)])
        if cur.is_zero(loan.principal) and cur.is_zero(loan.carried):
            loan._paid_off()
        return interest

    def _paid_off(self):
        for rec in self:
            day = rec.branch_id._today()
            by, left = day, rec.branch_id.loan_return_days
            while left > 0:
                by += timedelta(days=1)
                left -= by.weekday() < 5
            rec.write({"state": "closed", "closed_date": day, "return_by": by})

    def action_receive(self):
        self.ensure_one()
        return self.env["gold.pay"]._open(loan=self)

    def _room(self):
        """How much the loan can grow at today's value."""
        self.ensure_one()
        others, best = self._others(), 0.0
        for step in self.env["gold.ltv"].search([("company_id", "=", self.company_id.id)]) or [None]:
            most = self.value_now * (step.percent if step else 75.0) / 100 / self._grown(1.0) - self.interest_now
            if step and step.amount_to:
                most = min(most, step.amount_to - others)
            best = max(best, most - self.principal)
        return self.currency_id.round(max(best, 0.0))

    def action_topup(self):
        self.ensure_one()
        if self.state != "open":
            raise UserError(self.env._("Only a running loan can grow."))
        return self.env["gold.pay"]._open(loan=self, topup=True)

    def action_renew(self):
        for rec in self:
            if rec.state != "open":
                raise UserError(self.env._("Only a running loan can be renewed."))
            if rec.currency_id.compare_amounts(rec.interest_now, 0) > 0:
                raise UserError(self.env._("The interest of %s must be paid first.", rec.branch_id._money(rec.interest_now)))
            rec.customer_id._ready()
            if rec._grown(rec.principal) > rec.value_now * self.env["gold.ltv"]._percent(rec.principal + rec._others(), rec.company_id) / 100:
                raise UserError(self.env._("At today's value the loan is above the limit. The customer must first pay a part."))
            day = rec.branch_id._today()
            rec._count_interest()
            rec.sudo().write({"due_date": day + relativedelta(months=rec.months), "renewals": rec.renewals + 1})

    def action_release(self):
        for rec in self:
            if rec.state != "closed":
                raise UserError(self.env._("The loan must be fully paid first."))
            if not rec.return_ok:
                raise UserError(self.env._("Check the weight and purity with the customer against the certificate first."))
            if rec.collector and not rec.collector_proof:
                raise UserError(self.env._("Add the papers of the person who collects."))
            rec.sudo().write({"state": "released", "released_date": rec.branch_id._today()})
            rec.item_ids._go("released", self.env._("Given back to %s", rec.collector or rec.customer_id.name))

    def action_refuse(self):
        for rec in self:
            if rec.state != "draft":
                raise UserError(self.env._("This loan is already given."))
            rec.item_ids._go("returned", self.env._("Given back to the customer"))
            rec.state = "refused"

    def action_notice(self):
        self.env["gold.customer"]._need_manager()
        for rec in self:
            day = rec.branch_id._today()
            if rec.state != "open" or not rec.due_date or rec.due_date >= day:
                raise UserError(self.env._("A notice is for a running loan after its due date."))
            rec.sudo().write({"state": "notice", "notice_date": day, "auction_from": day + timedelta(days=rec.branch_id.notice_days)})

    def action_auction_failed(self):
        self.env["gold.customer"]._need_manager()
        for rec in self.filtered(lambda r: r.state == "notice"):
            rec.auction_tries += 1

    def action_auction(self):
        """Take the auction money. What is left after the debt and the costs belongs to the customer."""
        self.env["gold.customer"]._need_manager()
        self.ensure_one()
        if self.state != "notice" or self.auction_from > self.branch_id._today():
            raise UserError(self.env._("The auction can take place from %s.", self.auction_from))
        if not self.auction_buyer_id or self.auction_amount <= 0:
            raise UserError(self.env._("Enter the buyer and the price of the auction."))
        if self.currency_id.compare_amounts(self.auction_amount, self.reserve) < 0:
            raise UserError(self.env._("The price is below the lowest auction price of %s.", self.branch_id._money(self.reserve)))
        if self.auction_cost < 0 or self.auction_cost > self.auction_amount:
            raise UserError(self.env._("Check the auction costs."))
        return self.env["gold.pay"]._open(loan=self, auction=True)

    def _auctioned(self):
        self.ensure_one()
        self._count_interest()
        loan, branch, cur = self.sudo(), self.branch_id.sudo(), self.currency_id
        rest = loan.auction_amount - loan.auction_cost
        interest = min(rest, cur.round(loan.carried))
        principal = min(rest - interest, loan.principal)
        income = interest + loan.auction_cost
        if income:
            branch._entry(self.customer_id._partner(), self.env._("%s: interest and auction costs", self.name),
                          [(branch.loan_account_id, income, 0.0), (branch.interest_account_id, 0.0, income)])
        loan.write({"state": "auctioned", "principal": loan.principal - principal, "carried": loan.carried - interest,
                    "surplus": cur.round(rest - interest - principal)})
        self.item_ids._go("auctioned", self.env._("Auctioned to %s", self.auction_buyer_id.name))
        return interest

    def action_surplus(self):
        self.ensure_one()
        return self.env["gold.pay"]._open(loan=self, surplus=True)
