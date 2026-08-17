import io
from odoo import models
from odoo.tools import date_utils
from datetime import datetime
import base64
from xlsxwriter import Workbook

class CorporateTaxXlsxReport(models.AbstractModel):
    _name = 'report.uae_vat_declaration.report_xlsx'
    _inherit = 'report.report_xlsx.abstract'

    def generate_xlsx_report(self, workbook, data, records):
        worksheet = workbook.add_worksheet("Corporate Tax Report")

        # Define new formats
        title_format = workbook.add_format({'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'center'})
        title_format_sub = workbook.add_format({'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'left'})
        subtitle_format = workbook.add_format({'font_name': 'Arial', 'font_size': 14, 'align': 'left'})
        header_format = workbook.add_format({
            'bold': True, 'font_name': 'Arial', 'font_size': 12, 'align': 'center',
            'bg_color': '#D3D3D3', 'border': 1
        })
        cell_format = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'border': 1})
        currency_format = workbook.add_format({
            'num_format': '#,##0.00 "AED"',
            'font_name': 'Arial',
            'font_size': 10,
            'border': 1,
            'align': 'center',
        })
        date_format = workbook.add_format(
            {'num_format': 'yyyy-mm-dd', 'font_name': 'Arial', 'font_size': 10, 'border': 1})

        # Header section
        worksheet.merge_range('A1:B1', "Corporate Tax Report", title_format)
        worksheet.write("A2", "Corporate Tax Number:", header_format)
        worksheet.write("B2", records.trn, cell_format)
        worksheet.write("A3", "Report Date:", header_format)
        worksheet.write("B3", datetime.today().strftime('%Y-%m-%d'), date_format)

        # Column headers for income and expenses
        worksheet.merge_range("A5:B5", "Income Details", title_format_sub)
        worksheet.write("A6", "Income (AED)", header_format)
        worksheet.write("B6", records.income, currency_format)
        worksheet.write("A7", "Other Income (AED)", header_format)
        worksheet.write("B7", records.other_income, currency_format)

        # Expenses section
        worksheet.merge_range("A9:B9", "Expense Details", title_format_sub)
        worksheet.write("A10", "Expenses (AED)", header_format)
        worksheet.write("B10", records.expense, currency_format)
        worksheet.write("A11", "Other Expenses (AED)", header_format)
        worksheet.write("B11", records.other_expense, currency_format)

        # Total balance (optional, can be uncommented)
        worksheet.merge_range("A13:B13", "Tax Calculation Summary", title_format_sub)
        worksheet.write("A14", "Calculated Tax (AED)", header_format)
        worksheet.write("B14", records.income_total, currency_format)  # Or use a formula if preferred

        # Close the workbook
        workbook.close()
