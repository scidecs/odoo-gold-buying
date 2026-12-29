# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError
from odoo.tools import formatLang

from . import compat


class GoldBranch(models.Model):
    _inherit = "gold.branch"

    def _money(self, amount):
        return formatLang(self.env, amount, currency_obj=self.currency_id)

    def _pay(self, partner, amount, journal, memo, inbound=True, supplier=False, **extra):
        """Record money received or given back as a posted Odoo payment.

        Reception has no accounting rights, so this runs with sudo after the checks of the calling method.
        """
        self.ensure_one()
        company, currency = self.company_id, self.currency_id
        if currency.compare_amounts(amount, 0) <= 0:
            raise UserError(self.env._("Enter an amount above zero."))
        journal = journal.sudo()
        if journal.company_id != company or journal.type not in ("cash", "bank", "credit"):
            raise UserError(self.env._("Choose a cash, bank or card journal of %s.", company.name))
        if journal.currency_id and journal.currency_id != currency:
            raise UserError(self.env._("%s uses another currency.", journal.name))
        direction = "inbound" if inbound else "outbound"
        payment = self.env["account.payment"].sudo().with_company(company).create(dict({
            "payment_type": direction, "partner_type": "supplier" if supplier else "customer", "partner_id": partner.id,
            "amount": amount, "currency_id": currency.id, "journal_id": journal.id, "date": self._today(), "ref" if compat.ODOO_MAJOR < 18 else "memo": memo},
            **extra))
        if compat.ODOO_MAJOR >= 18 and not payment.outstanding_account_id:
            payment.outstanding_account_id = payment._get_outstanding_account(direction)
        payment.action_post()
        return payment

    def _general_journal(self):
        self.ensure_one()
        journal = self.env["account.journal"].sudo().search(
            [("type", "=", "general"), ("company_id", "=", self.company_id.id)], limit=1)
        if not journal:
            raise UserError(self.env._("Create a journal of type Miscellaneous for %s first.", self.company_id.name))
        return journal

    def _entry(self, partner, memo, lines):
        """Post a miscellaneous entry. lines: (account, debit, credit)"""
        move = self.env["account.move"].sudo().with_company(self.company_id).create({
            "move_type": "entry", "journal_id": self._general_journal().id, "date": self._today(), "ref": memo,
            "line_ids": [(0, 0, {"name": memo, "account_id": account.id, "partner_id": partner.id, "debit": debit, "credit": credit})
                         for account, debit, credit in lines]})
        move.action_post()
        return move

    def _match(self, *records):
        """Reconcile the open receivable or payable lines of the given entries and payments, account by account."""
        lines = self.env["account.move.line"].sudo()
        for rec in records:
            moves = rec.sudo() if rec._name == "account.move" else rec.sudo().move_id
            lines |= moves.line_ids.filtered(lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
                                             and not l.reconciled and l.parent_state == "posted")
        for account in lines.account_id:
            todo = lines.filtered(lambda l: l.account_id == account)
            if any(l.balance > 0 for l in todo) and any(l.balance < 0 for l in todo):
                todo.reconcile()
