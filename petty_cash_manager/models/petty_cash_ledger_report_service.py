# -*- coding: utf-8 -*-
from odoo import models, fields, api


class PettyCashLedgerReportService(models.AbstractModel):
    _name = "petty.cash.ledger.report"
    _description = "Petty Cash Ledger Report Service"

    @api.model
    def _default_period(self):
        today = fields.Date.context_today(self)
        start = today.replace(day=1)
        return start, today

    @api.model
    def get_report_data(self, card_id=False, date_from=False, date_to=False, target_move="posted", group_by_move=True):
        company = self.env.company
        Card = self.env["petty.cash.card"].sudo()
        cards = Card.search([("company_id", "=", company.id)], order="employee_id, name")

        if not date_from or not date_to:
            df, dt = self._default_period()
            date_from = date_from or df
            date_to = date_to or dt

        selected = None
        if card_id:
            card = Card.browse(int(card_id)).exists()
        else:
            card = cards[:1]
            card_id = card.id if card else False

        if card:
            selected = {
                "id": card.id,
                "name": card.name,
                "employee_name": card.employee_id.name or "",
                "department": (card.employee_id.department_id.name if card.employee_id and card.employee_id.department_id else ""),
                "job": (card.employee_id.job_id.name if card.employee_id and card.employee_id.job_id else ""),
                "account_display": (card.account_id.display_name if card.account_id else ""),
            }

        lines = []
        totals = {"debit": 0.0, "credit": 0.0, "balance": 0.0}
        grouped = []

        if card_id:
            wiz = self.env["petty.cash.ledger.wizard"].sudo().create({
                "company_id": company.id,
                "card_id": int(card_id),
                "date_from": date_from,
                "date_to": date_to,
                "target_move": target_move or "posted",
                "group_by_move": bool(group_by_move),
                "show_running_balance": True,
            })
            lines, totals = wiz._get_lines()

            if group_by_move:
                by_move = {}
                order_keys = []
                for ln in lines:
                    key = (ln["move_id"], ln["move"])
                    if key not in by_move:
                        by_move[key] = {
                            "move_id": ln["move_id"],
                            "move": ln["move"],
                            "date": ln["date"],
                            "journal": ln["journal"],
                            "ref": ln["ref"],
                            "debit": 0.0,
                            "credit": 0.0,
                            "lines": [],
                        }
                        order_keys.append(key)
                    by_move[key]["debit"] += ln["debit"]
                    by_move[key]["credit"] += ln["credit"]
                    by_move[key]["lines"].append(ln)
                grouped = [by_move[k] for k in order_keys]

        return {
            "company_id": company.id,
            "cards": [{"id": c.id, "name": c.name, "employee_name": c.employee_id.name or ""} for c in cards],
            "selected": selected,
            "filters": {
                "card_id": int(card_id) if card_id else None,
                "date_from": str(date_from) if date_from else None,
                "date_to": str(date_to) if date_to else None,
                "target_move": target_move or "posted",
                "group_by_move": bool(group_by_move),
            },
            "period_start": str(date_from),
            "period_end": str(date_to),
            "totals": totals,
            "lines": lines,
            "grouped": grouped,
        }

    @api.model
    def export_pdf(self, card_id, date_from=False, date_to=False, target_move="posted", group_by_move=True):
        wiz = self.env["petty.cash.ledger.wizard"].sudo().create({
            "company_id": self.env.company.id,
            "card_id": int(card_id),
            "date_from": date_from,
            "date_to": date_to,
            "target_move": target_move or "posted",
            "group_by_move": bool(group_by_move),
            "show_running_balance": True,
        })
        return wiz.action_print_pdf()

    @api.model
    def export_xlsx(self, card_id, date_from=False, date_to=False, target_move="posted", group_by_move=True):
        wiz = self.env["petty.cash.ledger.wizard"].sudo().create({
            "company_id": self.env.company.id,
            "card_id": int(card_id),
            "date_from": date_from,
            "date_to": date_to,
            "target_move": target_move or "posted",
            "group_by_move": bool(group_by_move),
            "show_running_balance": True,
        })
        return wiz.action_export_xlsx()
