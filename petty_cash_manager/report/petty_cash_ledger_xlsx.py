# -*- coding: utf-8 -*-
from odoo import models


class PettyCashLedgerXlsx(models.AbstractModel):
    _name = "report.petty_cash_manager.petty_cash_ledger_xlsx"
    _inherit = "report.report_xlsx.abstract"
    _description = "Petty Cash Ledger XLSX"

    def generate_xlsx_report(self, workbook, data, wizard):
        wizard.ensure_one()
        lines, totals = wizard._get_lines()

        sheet = workbook.add_worksheet("Petty Cash Ledger")
        bold = workbook.add_format({"bold": True})
        money = workbook.add_format({"num_format": "#,##0.00"})
        date_fmt = workbook.add_format({"num_format": "yyyy-mm-dd"})
        header = workbook.add_format({"bold": True, "bg_color": "#F2F2F2", "border": 1})

        row = 0
        sheet.write(row, 0, "Petty Cash Ledger", workbook.add_format({"bold": True, "font_size": 14}))
        row += 2

        sheet.write(row, 0, "Employee", bold)
        sheet.write(row, 1, wizard.employee_id.name or "")
        sheet.write(row, 3, "Card", bold)
        sheet.write(row, 4, wizard.card_id.display_name or "")
        row += 1
        sheet.write(row, 0, "Account", bold)
        sheet.write(row, 1, wizard.card_id.account_id.display_name if wizard.card_id.account_id else "")
        sheet.write(row, 3, "Period", bold)
        sheet.write(row, 4, f"{wizard.date_from or ''} - {wizard.date_to or ''}")
        row += 2

        cols = ["Date", "Journal", "Move", "Ref", "Label", "Partner", "Debit", "Credit", "Balance"]
        for c, name in enumerate(cols):
            sheet.write(row, c, name, header)
        row += 1

        for ln in lines:
            sheet.write(row, 0, ln["date"])
            sheet.write(row, 1, ln["journal"])
            sheet.write(row, 2, ln["move"])
            sheet.write(row, 3, ln["ref"])
            sheet.write(row, 4, ln["label"])
            sheet.write(row, 5, ln["partner"])
            sheet.write_number(row, 6, ln["debit"], money)
            sheet.write_number(row, 7, ln["credit"], money)
            sheet.write_number(row, 8, ln["balance"], money)
            row += 1

        # totals
        sheet.write(row, 5, "Totals", bold)
        sheet.write_number(row, 6, totals["debit"], money)
        sheet.write_number(row, 7, totals["credit"], money)
        sheet.write_number(row, 8, totals["balance"], money)

        # column widths
        sheet.set_column(0, 0, 12)
        sheet.set_column(1, 1, 18)
        sheet.set_column(2, 2, 16)
        sheet.set_column(3, 3, 18)
        sheet.set_column(4, 4, 28)
        sheet.set_column(5, 5, 22)
        sheet.set_column(6, 8, 12)
