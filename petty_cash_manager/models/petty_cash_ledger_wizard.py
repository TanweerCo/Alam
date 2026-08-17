# -*- coding: utf-8 -*-
from odoo import models, fields, api
from datetime import date


class PettyCashLedgerWizard(models.TransientModel):
    _name = "petty.cash.ledger.wizard"
    _description = "Petty Cash Ledger Wizard"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    card_id = fields.Many2one(
        "petty.cash.card",
        string="Petty Cash Card",
        required=True,
        domain="[('company_id', '=', company_id)]",
    )
    employee_id = fields.Many2one(related="card_id.employee_id", readonly=True)
    account_id = fields.Many2one(related="card_id.account_id", readonly=True)

    date_from = fields.Date(default=lambda self: date.today().replace(day=1))
    date_to = fields.Date(default=lambda self: date.today())
    target_move = fields.Selection(
        [("posted", "Posted Entries"), ("all", "All Entries")],
        default="posted",
        required=True,
    )
    show_running_balance = fields.Boolean(default=True)
    group_by_move = fields.Boolean(string="Group by Journal Entry", default=True)

    def _domain_lines(self):
        self.ensure_one()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("account_id", "=", self.card_id.account_id.id),
        ]
        if self.target_move == "posted":
            domain.append(("parent_state", "=", "posted"))
        if self.date_from:
            domain.append(("date", ">=", self.date_from))
        if self.date_to:
            domain.append(("date", "<=", self.date_to))
        return domain

    def _get_lines(self):
        '''Return (lines, totals). Lines are dicts for QWeb/XLSX/UI.'''
        self.ensure_one()
        AML = self.env["account.move.line"].sudo()

        domain = self._domain_lines()
        lines_rs = AML.search(domain, order="date, move_id, id")

        balance = 0.0
        lines = []
        for l in lines_rs:
            balance += (l.debit - l.credit)
            lines.append({
                "id": l.id,
                "date": l.date and l.date.strftime("%Y-%m-%d") or "",
                "journal": l.journal_id.display_name or "",
                "move": l.move_id.name or "",
                "move_id": l.move_id.id,
                "ref": l.ref or (l.move_id.ref or ""),
                "label": l.name or "",
                "partner": l.partner_id.display_name or "",
                "debit": float(l.debit),
                "credit": float(l.credit),
                "balance": float(balance),
            })

        totals = {
            "debit": sum(x["debit"] for x in lines),
            "credit": sum(x["credit"] for x in lines),
            "balance": float(balance),
        }
        return lines, totals

    def action_print_pdf(self):
        self.ensure_one()
        return self.env.ref("petty_cash_manager.action_report_petty_cash_ledger_pdf").report_action(self)

    def action_export_xlsx(self):
        self.ensure_one()
        return self.env.ref("petty_cash_manager.action_report_petty_cash_ledger_xlsx").report_action(self)
