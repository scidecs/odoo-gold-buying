# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError


class GoldPay(models.TransientModel):
    _name = "gold.pay"
    _description = "Pay or Receive"

    deal_id = fields.Many2one("gold.deal")
    sale_id = fields.Many2one("gold.sale")
    loan_id = fields.Many2one("gold.loan")
    purpose = fields.Selection([("customer", "Pay the Customer"), ("lender", "Pay the Lender"), ("refund", "Receive From the Customer"),
                                ("sale", "Receive From the Buyer"), ("lend", "Give the Loan"), ("topup", "Add to the Loan"), ("repay", "Receive on the Loan"),
                                ("auction", "Receive From the Auction"), ("surplus", "Give Back the Surplus")], required=True, readonly=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    journal_id = fields.Many2one("account.journal", string="Cash or Bank", domain="[('type', 'in', ('cash', 'bank')), ('company_id', '=', company_id)]")
    amount = fields.Monetary(required=True)
    reference = fields.Char(help="UTR or cheque number.")
    hint = fields.Char(compute="_compute_hint")

    @api.model
    def _open(self, deal=None, sale=None, loan=None, lender=False, auction=False, surplus=False, topup=False):
        rec = deal or sale or loan
        if deal:
            if lender:
                purpose, amount = "lender", deal.release_amount
            elif deal.due > 0:
                purpose, amount = "customer", deal.due
            elif deal.due < 0 and (deal.state == "bought" or deal.release_charge):
                purpose, amount = "refund", -deal.due
            elif deal.state == "bought" and deal.paid > 0:
                purpose, amount = "refund", deal.paid
            else:
                raise UserError(self.env._("There is nothing to pay on %s.", deal.name))
        elif sale:
            purpose, amount = "sale", sale.due
            if amount <= 0:
                raise UserError(self.env._("There is nothing to receive on %s.", sale.name))
        elif auction:
            purpose, amount = "auction", loan.auction_amount
        elif surplus:
            purpose, amount = "surplus", loan.surplus
        elif topup:
            purpose, amount = "topup", 0.0
        elif loan.state == "draft":
            purpose, amount = "lend", loan.amount
        else:
            purpose, amount = "repay", loan.owed
            if loan.state not in ("open", "notice"):
                raise UserError(self.env._("There is nothing to receive on %s.", loan.name))
        wizard = self.create({"deal_id": deal.id if deal else False, "sale_id": sale.id if sale else False, "loan_id": loan.id if loan else False,
                              "purpose": purpose, "amount": amount, "company_id": rec.company_id.id})
        return {"type": "ir.actions.act_window", "name": dict(self._fields["purpose"]._description_selection(self.env))[purpose],
                "res_model": "gold.pay", "res_id": wizard.id, "view_mode": "form", "target": "new"}

    @api.depends("purpose", "amount", "loan_id", "deal_id")
    def _compute_hint(self):
        for rec in self:
            rec.hint = False
            if rec.purpose == "customer":
                branch = rec.deal_id.branch_id
                left = max(branch.cash_limit - self.env["gold.money"]._cash_today(rec.deal_id.customer_id, branch), 0.0)
                rec.hint = self.env._("Cash you may still give this customer today: %s.", branch._money(left))
            elif rec.purpose == "repay":
                rec.hint = self.env._("Interest until today: %s. It is taken first.", rec.loan_id.branch_id._money(rec.loan_id.interest_now))
            elif rec.purpose == "topup":
                rec.hint = self.env._("At today's value the loan can grow by %s.", rec.loan_id.branch_id._money(rec.loan_id._room()))

    def action_confirm(self):
        self.ensure_one()
        if not self.journal_id:
            raise UserError(self.env._("Choose the cash or bank it goes through."))
        rec = self.deal_id or self.sale_id or self.loan_id
        rec.check_access("write") if hasattr(rec, "check_access") else rec.check_access_rule("write")
        getattr(self, "_do_" + self.purpose)()
        return {"type": "ir.actions.act_window_close"}

    def _money(self, way, name, partner, customer=None, **kw):
        rec = self.deal_id or self.sale_id or self.loan_id
        return self.env["gold.money"]._record(rec.branch_id, partner, self.journal_id, self.amount, way, name, customer=customer,
                                              reference=self.reference, **kw)

    def _need_reference(self):
        if self.journal_id.type != "cash" and not self.reference:
            raise UserError(self.env._("Enter the bank reference (UTR or cheque number)."))

    def _do_customer(self):
        deal, customer = self.deal_id, self.deal_id.customer_id
        customer._ready()
        if deal.state != "bought" or deal.currency_id.compare_amounts(self.amount, deal.due) > 0:
            raise UserError(self.env._("You owe the customer %s.", deal.branch_id._money(deal.due)))
        if self.journal_id.type == "cash":
            given = self.env["gold.money"]._cash_today(customer, deal.branch_id)
            if deal.currency_id.compare_amounts(given + self.amount, deal.branch_id.cash_limit) > 0:
                raise UserError(self.env._("The cash limit is %(limit)s for a customer and day, over all deals. Pay the rest by bank.",
                                           limit=deal.branch_id._money(deal.branch_id.cash_limit)))
        self._need_reference()
        self._money("out", self.env._("%s: price of the gold", deal.name), customer._partner(), customer, supplier=True, deal_id=deal.id)
        deal._settle_money()

    def _do_lender(self):
        deal, customer = self.deal_id, self.deal_id.customer_id
        if deal.released or deal.currency_id.compare_amounts(self.amount, deal.release_amount):
            raise UserError(self.env._("Pay exactly %s, once.", deal.branch_id._money(deal.release_amount)))
        self._need_reference()
        self._money("out", self.env._("%(deal)s: paid to %(lender)s for the customer", deal=deal.name, lender=deal.lender), customer._partner(), customer,
                    supplier=True, deal_id=deal.id)
        deal.sudo().released = True

    def _do_refund(self):
        deal, customer = self.deal_id, self.deal_id.customer_id
        most = -deal.due if deal.due < 0 else deal.paid
        if deal.currency_id.compare_amounts(self.amount, most) > 0:
            raise UserError(self.env._("The customer owes %s.", deal.branch_id._money(most)))
        self._money("in", self.env._("%s: received from the customer", deal.name), customer._partner(), customer, supplier=True, deal_id=deal.id)
        if deal.state == "bought":
            deal._settle_money()
        elif deal.currency_id.is_zero(deal.due):
            deal._charge_entry()

    def _do_sale(self):
        sale = self.sale_id
        if sale.currency_id.compare_amounts(self.amount, sale.due) > 0:
            raise UserError(self.env._("The buyer owes %s.", sale.branch_id._money(sale.due)))
        self._money("in", self.env._("%s: received from the buyer", sale.name), sale.partner_id, sale_id=sale.id)
        sale._settle_money()

    def _loan_money(self, way, name, partner=None, interest=0.0):
        loan = self.loan_id
        loan.branch_id._need("loan_account_id", "interest_account_id")
        return self._money(way, name, partner or loan.customer_id._partner(), loan.customer_id, loan_id=loan.id, interest=interest,
                           extra={"destination_account_id": loan.branch_id.sudo().loan_account_id.id})

    def _do_lend(self):
        loan = self.loan_id
        if loan.state != "draft" or loan.currency_id.compare_amounts(self.amount, loan.amount):
            raise UserError(self.env._("Give exactly %s.", loan.branch_id._money(loan.amount)))
        loan.action_lend()  # every check again: something may have changed since the window was opened
        self._need_reference()
        self._loan_money("out", self.env._("%s: loan given", loan.name))
        loan._given()

    def _do_topup(self):
        loan = self.loan_id
        loan.customer_id._ready()
        if loan.state != "open" or loan.currency_id.compare_amounts(self.amount, loan._room()) > 0:
            raise UserError(self.env._("The loan can grow by at most %s.", loan.branch_id._money(loan._room())))
        self._need_reference()
        loan._count_interest()
        self._loan_money("out", self.env._("%s: added to the loan", loan.name))
        loan.sudo().principal += self.amount

    def _do_repay(self):
        loan = self.loan_id
        if self.amount <= 0:
            raise UserError(self.env._("Enter an amount above zero."))
        interest = loan._received(self.amount)
        self._loan_money("in", self.env._("%s: received from the customer", loan.name), interest=interest)

    def _do_auction(self):
        loan = self.loan_id
        loan.action_auction()
        if loan.currency_id.compare_amounts(self.amount, loan.auction_amount):
            raise UserError(self.env._("Receive exactly %s.", loan.branch_id._money(loan.auction_amount)))
        interest = loan._auctioned()
        self._loan_money("in", self.env._("%(loan)s: auction, paid by %(buyer)s", loan=loan.name, buyer=loan.auction_buyer_id.name), interest=interest)

    def _do_surplus(self):
        loan = self.loan_id
        if loan.currency_id.compare_amounts(self.amount, loan.surplus) or self.amount <= 0:
            raise UserError(self.env._("Give back exactly %s.", loan.branch_id._money(loan.surplus)))
        self._need_reference()
        self._loan_money("out", self.env._("%s: surplus of the auction", loan.name))
        loan.sudo().surplus = 0.0
