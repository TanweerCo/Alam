from odoo import models, fields, api , _
import io
import xlsxwriter
from odoo.http import content_disposition, request
from odoo import http
import logging
import qrcode
import base64
from io import BytesIO

from xlsxwriter import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from datetime import datetime

_logger = logging.getLogger(__name__)
from datetime import datetime

class CorporateTax(models.Model):
    _name = 'corporate.tax'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Corporate Tax'

    name = fields.Char(string='Corporate Tax', readonly=True, default=lambda self: _('New'), unique=True)
    trn = fields.Char(string='TRN', related='vat_registration_id.trn', readonly=True, store=True)
    legal_name = fields.Char(string='Legal Name of Entity', related='vat_registration_id.legal_name_english', readonly=True, store=True)
    status = fields.Selection([('draft', 'Draft'), ('done', 'Done')], string='Status', default='draft')
    vat_registration_id = fields.Many2one('vat.registration', string='VAT Registration', required=True, domain="[('tax_type', '=', 'corporate_tax')]")

    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.company.currency_id)
    move_id = fields.Many2one("account.move.line", string="Account Move")
    account_id = fields.Many2one('account.account', string='Account')
    total_debit = fields.Float(string="Total Debit")
    total_credit = fields.Float(string="Total Credit")
    total_current_balance = fields.Float(string='Total Corporate Tax')
    corporate_tax_number = fields.Char(string='Corporate Tax Number', related='vat_registration_id.company_corprate_tax', readonly=True, store=True)

    corporate_tax_line = fields.One2many(
        comodel_name='corporate.tax.line',
        inverse_name='corporate_id',
        string='Corporate Tax Line',
        required=False)
    comprehensive_tax_line = fields.One2many(
            comodel_name='comprehensive.tax.line',
            inverse_name='corporate_id',
            string='Statement of Other Comprehensive Income',
            required=False)
    financial_position_tax_line = fields.One2many(
            comodel_name='financial_position.tax.line',
            inverse_name='corporate_id',
            string='Statement of Financial Position',
            required=False)

    line_type = fields.Selection(
        selection=[
            ('operating_revenue', 'Operating Revenue (AED)'),
            ('expenditure_incurred_in_deriving', 'Expenditure Incurred In Deriving Operating Revenue (AED)'),
            ('gross_profit_loss', 'Gross Profit Loss (AED)'),
            ('non_operating_expense', 'Non Operating Expense (AED)'),
            ('salaries_wages_and_related', 'Salaries , Wages And Related (AED)'),
            ('depreciation_and_amortisation', 'Depreciation And Amortisation (AED)'),
            ('fines_and_penalties', 'Fines And Penalties (AED)'),
            ('Donations', 'Donations (AED)'),
            ('client_entertainment_expenses', 'Client Entertainment Expenses (AED)'),
            ('other_expenses', 'Others Expenses (AED)'),
            ('net_non_operating_expenses', 'Non-Operating Expenses (Excluding other Items Listed Below) (AED)'),
            ('non_operating_revenue', 'Non-operating Revenue '),
            ('dividends_received', 'Dividends Received (AED)'),
            ('other_non_operating_revenue', 'Other Non Operating Revenue (AED)'),
            ('other_items', 'other Items (AED)'),
            ('interest_income', 'Interest Income (AED)'),
            ('interest_expenses', 'Interest Expenses (AED)'),
            ('net_interest_income', 'Net Interest Income (Expenses) (AED)'),
            ('gains_on_disposal_of_assets', 'Gains On Disposal of Assets (AED)'),
            ('losses_on_disposal_of_assets', 'Losses On Disposal of Assets (AED)'),
            ('net_gains_losses_on_disposal_of_assets', 'Net Gains /Losses On Disposal of Assets (AED)'),
            ('foreign_exchange_gains', 'Foreign Exchange Gains (AED)'),
            ('foreign_exchange_losses', 'Foreign Exchange Losses (AED)'),
            ('net_foreign_exchange_losses_gains', 'Net Gains / (Losses) Foreign Exchange (AED)'),
            ('net_profit_loss', 'Net Profit / Loss (AED)'),
        ]
        , string="Profit & Loss Type",
    )

    comprehensive_type = fields.Selection(
        selection=[
            ('i_reclassified_statement', 'Income that will not be reclassified to the income statement (AED)'),
            ('l_reclassified_statement', 'Losses that will not be reclassified to the income statement (AED)'),
            ('income_reclassified_statement', 'Income that may be reclassified to the income statement (AED)'),
            ('losses_reclassified_statement', 'Losses that may be reclassified to the  income statement (AED)'),
            ('comprehensive_tax_income', 'Other income reported in other comprehensive income for the year, net of tax  (AED)'),
            ('losses_comprehensive_tax_income', 'Other losses reported in other comprehensive income for the year, net of tax  (AED)'),
            ('total_income_losses_comprehensive_tax_income', 'Total comprehensive income for the year  (AED)'),
        ]
        , string="comprehensive Type",
    )
    financial_position_type = fields.Selection(
        selection=[
            ('assets', 'Assets'),
            ('assets_current', 'Current Assets (AED)'),
            ('total_assets_current', 'Total current assets (AED)'),
            ('non_current_assets', 'Non-current Assets'),
            ('Property_plant_and_equipment', 'Property, plant and equipment (AED)'),
            ('intangible_assets', 'Intangible assets (AED)'),
            ('financial_assets', 'Financial assets (AED)'),
            ('other_non_current_assets', 'Other non-current assets (AED)'),
            ('total_non_current_assets', 'Total non-current assets (AED)'),
            ('total_assets', 'Total assets (AED)'),
            ('liabilities', 'Liabilities'),
            ('total_current_liabilities', 'Total current liabilities (AED)'),
            ('total_non_current_liabilities', 'Total non-current liabilities (AED)'),
            ('total_liabilities', 'Total liabilities (AED)'),
            ('equity', 'Equity'),
            ('share_capital', 'Share capital (AED)'),
            ('retained_earnings', 'Retained earnings (AED)'),
            ('other_equity', 'Other equity (AED)'),
            ('total_equity', 'Total equity  (AED)'),
            ('total_equity_and_liabilities', 'Total equity and liabilities  (AED)'),
            ('average_number_employees_period', 'Average number of employees during the Tax Period'),
        ]
        , string="Financial Position Type",
    )

    net_profit = fields.Float(string="Net Profit", store=True)
    corporate_tax = fields.Float(string="Corporate Tax", compute='_compute_corporate_tax', store=True)

    amount = fields.Float(string="Amount", compute='_compute_account_balance', store=True)

    income_total = fields.Float(string="Total Income Balance", compute='_compute_income_balance')
    income = fields.Float(string="Income", compute='_compute_income_balance')
    other_income = fields.Float(string="Other Income", compute='_compute_income_balance')
    expense = fields.Float(string="Expense", compute='_compute_income_balance')
    other_expense = fields.Float(string="Other Expense", compute='_compute_income_balance')

    total_corporate_tax = fields.Float(string="Corporate Tax")
    total_corporate_tax_amount = fields.Float(string="Corporate Tax" , compute="_compute_amount_corporate")
    start_date = fields.Date(string="Start Date", required=True)
    end_date = fields.Date(string="End Date", required=True)

    current_datetime = fields.Char(string="Current Date and Time", compute="_compute_current_datetime")
    effective_reg_date = fields.Date(string='Effective Registration Date', related='vat_registration_id.effective_reg_date', store=True, readonly=True)

    qr_code = fields.Binary("QR Code", compute="generate_qr_code")


    @api.depends('net_profit')
    def _compute_amount_corporate(self):
        for record in self :
            if record.net_profit > 375000:
                record.total_corporate_tax_amount = (record.net_profit - 375000) * 0.09
            else:
                record.total_corporate_tax_amount = 0.0

    def action_create_corporate_line(self):
        self.corporate_tax_line.unlink()
        for record in self:
            # Retrieve all selection options for the 'code' field
            selection_options = self._fields['line_type'].selection or []
            for option in selection_options:
                code_id = option[0]
                code_name = option[1]
                if code_id == 'operating_revenue':
                    income_and_expense_accounts = self.env['account.account'].search([
                        ('account_type', '=', 'income')
                    ])
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'line_type': code_id,
                        'account_id': [(6, 0, income_and_expense_accounts.ids)],
                        'seq': 0,
                    })
                elif code_id == 'expenditure_incurred_in_deriving':
                    expense = self.env['account.account'].search([
                        ('account_type', '=', 'expense')
                    ])
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'line_type': code_id,
                        'account_id': [(6, 0, expense.ids)],
                        'seq': 0,
                    })
                elif code_id == 'other_expenses':
                    expense_cost = self.env['account.account'].search([
                        ('account_type', '=', 'expense_direct_cost')
                    ])
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'line_type': code_id,
                        'account_id': [(6, 0, expense_cost.ids)],
                        'seq': 0,
                    })
                elif code_id == 'interest_income':
                    income_other_id = self.env['account.account'].search([
                        ('account_type', '=', 'income_other_id')
                    ])
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'line_type': code_id,
                        'account_id': [(6, 0, income_other_id.ids)],
                        'seq': 0,
                    })

                elif code_id in ('non_operating_expense' , 'non_operating_revenue' , 'other_items'):
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'display_type': 'line_section',
                        'seq': 1,
                    })
                elif code_id in ('gross_profit_loss' , 'net_non_operating_expenses' , 'net_interest_income' , 'net_gains_losses_on_disposal_of_assets' , 'net_foreign_exchange_losses_gains' ,'net_profit_loss' ):
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'line_type': code_id,
                        'seq': 1,
                    })
                else:
                    program = self.env['corporate.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'line_type': code_id,
                        'seq': 0,
                    })
            for rec in record.corporate_tax_line:
                rec.action_create_update_method()
            record.action_calculate_line_auto()
            record.action_create_comprehensive_line()
            record.action_create_financial_position_line()
    def action_create_financial_position_line(self):
        self.financial_position_tax_line.unlink()
        for record in self:
            # Retrieve all selection options for the 'code' field
            selection_options = self._fields['financial_position_type'].selection or []
            for option in selection_options:
                code_id = option[0]
                code_name = option[1]
                if code_id == 'assets':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 0,
                    })
                elif code_id == 'assets_current':
                    asset_current_accounts = self.env['account.account'].search([
                        ('account_type', '=', 'asset_current')
                    ])
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'account_id': [(6, 0, asset_current_accounts.ids)],
                        'seq': 0,
                        'level': 2,
                    })
                elif code_id == 'total_assets_current':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 1,
                    })

                elif code_id == 'non_current_assets':
                    asset_non_current = self.env['account.account'].search([
                        ('account_type', '=', 'asset_non_current')
                    ])
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'account_id': [(6, 0, asset_non_current.ids)],
                        'seq': 0,
                        'level': 2,
                    })
                elif code_id == 'Property_plant_and_equipment':
                    asset_non_current = self.env['account.account'].search([
                        ('account_type', '=', 'asset_fixed')
                    ])
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'account_id': [(6, 0, asset_non_current.ids)],
                        'seq': 0,
                        'level': 2,
                    })
                elif code_id in ('intangible_assets' , 'financial_assets', 'other_non_current_assets'):
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 0,
                        'level': 2,
                    })
                elif code_id == 'total_non_current_assets':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 1,
                    })
                elif code_id == 'total_assets':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 1,
                    })
                elif code_id == 'liabilities':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 0,
                    })
                elif code_id == 'total_current_liabilities':
                    liability_current_accounts = self.env['account.account'].search([
                        ('account_type', '=', 'liability_current')
                    ])
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'account_id': [(6, 0, liability_current_accounts.ids)],
                        'seq': 0,
                        'level': 1,
                    })
                elif code_id == 'total_non_current_liabilities':
                    non_liability_current_accounts = self.env['account.account'].search([
                        ('account_type', '=', 'liability_non_current')
                    ])
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'account_id': [(6, 0, non_liability_current_accounts.ids)],
                        'seq': 0,
                        'level': 1,
                    })
                elif code_id == 'total_liabilities':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 0,
                    })
                elif code_id == 'equity':
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 0,
                    })
                elif code_id in ('share_capital', 'retained_earnings'):
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 0,
                        'level': 2,
                    })
                elif code_id == 'other_equity':
                    non_liability_current_accounts = self.env['account.account'].search([
                        ('account_type', '=', 'equity')
                    ])
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'account_id': [(6, 0, non_liability_current_accounts.ids)],
                        'seq': 0,
                        'level': 1,
                    })
                elif code_id in ('total_equity' , 'total_equity_and_liabilities' ,'average_number_employees_period'):
                    program = self.env['financial_position.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'financial_position_type': code_id,
                        'seq': 1,
                        'level': 0,
                    })
            #
            for rec in record.financial_position_tax_line:
                rec.action_create_update_method()
            record.action_calculate_auto_financial_position_line()

    def action_create_comprehensive_line(self):
        self.comprehensive_tax_line.unlink()
        for record in self:
            # Retrieve all selection options for the 'code' field
            selection_options = self._fields['comprehensive_type'].selection or []
            for option in selection_options:
                code_id = option[0]
                code_name = option[1]
                if code_id == 'total_income_losses_comprehensive_tax_income':
                    program = self.env['comprehensive.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'comprehensive_type': code_id,
                        'seq': 1,
                    })
                else:
                    program = self.env['comprehensive.tax.line'].create({
                        'corporate_id': record.id,
                        'name': code_name,
                        'comprehensive_type': code_id,
                        'seq': 0,
                    })
            for rec in record.comprehensive_tax_line:
                rec.action_create_update_method()
            record.action_auto_comprehensive_line()

    @api.onchange('corporate_tax_line' ,'corporate_tax_line.current_period')
    def action_calculate_line(self):
        for record in self:
            total_income_expenses = 0
            total_non_operating_expenses = 0
            total_non_operating_revenue = 0
            total_interest = 0
            total_gains = 0
            total_foreign = 0

            # Store lines to update later
            update_lines = {}

            for line in record.corporate_tax_line:
                # Accumulate totals
                if line.line_type == 'operating_revenue':
                    total_income_expenses += line.current_period
                elif line.line_type == 'expenditure_incurred_in_deriving':
                    total_income_expenses -= line.current_period
                elif line.line_type in (
                        'salaries_wages_and_related',
                        'depreciation_and_amortisation', 'fines_and_penalties',
                        'donations', 'client_entertainment_expenses', 'other_expenses'):
                    total_non_operating_expenses += line.current_period
                elif line.line_type in ('dividends_received', 'other_non_operating_revenue'):
                    total_non_operating_revenue += line.current_period
                elif line.line_type in ('interest_income', 'interest_expenses'):
                    total_interest += line.current_period
                elif line.line_type == 'gains_on_disposal_of_assets':
                    total_gains += line.current_period
                elif line.line_type == 'losses_on_disposal_of_assets':
                    total_gains -= line.current_period
                elif line.line_type == 'foreign_exchange_gains':
                    total_foreign += line.current_period
                elif line.line_type == 'foreign_exchange_losses':
                    total_foreign -= line.current_period

                # Cache lines to update later
                if line.line_type in (
                        'gross_profit_loss',
                        'net_non_operating_expenses',
                        'net_interest_income',
                        'net_gains_losses_on_disposal_of_assets',
                        'net_foreign_exchange_losses_gains',
                        'net_profit_loss'):
                    update_lines[line.line_type] = line

            # Perform updates
            if 'gross_profit_loss' in update_lines:
                update_lines['gross_profit_loss'].write({
                    'current_period': total_income_expenses
                })
            if 'net_non_operating_expenses' in update_lines:
                update_lines['net_non_operating_expenses'].write({
                    'current_period': total_non_operating_expenses
                })
            if 'net_interest_income' in update_lines:
                update_lines['net_interest_income'].write({
                    'current_period': total_interest
                })
            if 'net_gains_losses_on_disposal_of_assets' in update_lines:
                update_lines['net_gains_losses_on_disposal_of_assets'].write({
                    'current_period': total_gains
                })
            if 'net_foreign_exchange_losses_gains' in update_lines:
                update_lines['net_foreign_exchange_losses_gains'].write({
                    'current_period': total_foreign
                })
            income_total = (
                    total_income_expenses - total_non_operating_expenses +
                    total_non_operating_revenue + total_interest + total_gains + total_foreign
            )
            record.net_profit = income_total
            if 'net_profit_loss' in update_lines:
                update_lines['net_profit_loss'].write({
                    'current_period': income_total
                })

    @api.onchange('financial_position_tax_line', 'financial_position_tax_line.current_period')
    def action_calculate_financial_position_line(self):
        for record in self:
            total_assets_current = 0
            total_non_assets_current = 0
            liabilities = 0
            total_equity = 0

            # Store lines to update later
            update_lines = {}

            for line in record.financial_position_tax_line:
                # Accumulate totals
                if line.financial_position_type == 'assets_current':
                    total_assets_current += line.current_period
                elif line.financial_position_type in (
                'Property_plant_and_equipment', 'intangible_assets', 'financial_assets', 'other_non_current_assets'):
                    total_non_assets_current += line.current_period
                elif line.financial_position_type in ('total_current_liabilities', 'total_non_current_liabilities'):
                    liabilities += line.current_period
                elif line.financial_position_type in ('share_capital', 'retained_earnings', 'other_equity'):
                    total_equity += line.current_period

                # Cache lines to update later
                if line.financial_position_type in (
                        'total_assets_current',
                        'total_non_current_assets',
                        'total_assets',
                        'total_liabilities',
                        'total_equity',
                        'total_equity_and_liabilities',
                        'average_number_employees_period'):
                    update_lines[line.financial_position_type] = line

            # Perform updates
            if 'total_assets_current' in update_lines:
                update_lines['total_assets_current'].write({
                    'current_period': total_assets_current
                })
            if 'total_non_current_assets' in update_lines:
                update_lines['total_non_current_assets'].write({
                    'current_period': total_non_assets_current
                })
            if 'total_assets' in update_lines:
                update_lines['total_assets'].write({
                    'current_period': total_assets_current + total_non_assets_current
                })
            if 'total_liabilities' in update_lines:
                update_lines['total_liabilities'].write({
                    'current_period': liabilities
                })
            if 'total_equity' in update_lines:
                update_lines['total_equity'].write({
                    'current_period': total_equity
                })
            if 'total_equity_and_liabilities' in update_lines:
                update_lines['total_equity_and_liabilities'].write({
                    'current_period': total_equity + liabilities
                })

    def action_calculate_auto_financial_position_line(self):
        for record in self:
            total_assets_current = 0
            total_non_assets_current = 0
            liabilities = 0
            total_equity = 0


            # Store lines to update later
            update_lines = {}

            for line in record.financial_position_tax_line:
                # Accumulate totals
                if line.financial_position_type == 'assets_current':
                    total_assets_current += line.current_period
                elif line.financial_position_type  in ('Property_plant_and_equipment' , 'intangible_assets' , 'financial_assets', 'other_non_current_assets'):
                    total_non_assets_current += line.current_period
                elif line.financial_position_type in ( 'total_current_liabilities' , 'total_non_current_liabilities'):
                    liabilities += line.current_period
                elif line.financial_position_type in ('share_capital', 'retained_earnings' , 'other_equity'):
                    total_equity += line.current_period

                # Cache lines to update later
                if line.financial_position_type in (
                        'total_assets_current',
                        'total_non_current_assets',
                        'total_assets',
                        'total_liabilities',
                        'total_equity',
                        'total_equity_and_liabilities',
                        'average_number_employees_period'):
                    update_lines[line.financial_position_type] = line

            # Perform updates
            if 'total_assets_current' in update_lines:
                update_lines['total_assets_current'].write({
                    'current_period': total_assets_current
                })
            if 'total_non_current_assets' in update_lines:
                update_lines['total_non_current_assets'].write({
                    'current_period': total_non_assets_current
                })
            if 'total_assets' in update_lines:
                update_lines['total_assets'].write({
                    'current_period': total_assets_current + total_non_assets_current
                })
            if 'total_liabilities' in update_lines:
                update_lines['total_liabilities'].write({
                    'current_period': liabilities
                })
            if 'total_equity' in update_lines:
                update_lines['total_equity'].write({
                    'current_period': total_equity
                })
            if 'total_equity_and_liabilities' in update_lines:
                update_lines['total_equity_and_liabilities'].write({
                    'current_period': total_equity + liabilities
                })
            # if 'average_number_employees_period' in update_lines:
            #     update_lines['average_number_employees_period'].write({
            #         'current_period': total_equity + liabilities
            #     })

    def action_print_excel(self):
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})

        # Common formats
        title_format = workbook.add_format({'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'center'})
        title_format_centered = workbook.add_format(
            {'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'center'})
        title_format_right = workbook.add_format(
            {'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'right'})
        title_format_left = workbook.add_format({'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'left'})
        subtitle_format = workbook.add_format({'font_name': 'Arial', 'font_size': 14, 'align': 'left'})
        header_format = workbook.add_format({
            'bold': True,
            'font_name': 'Times New Roman',
            'font_size': 10,
            'align': 'center',
            'valign': 'vcenter',
            'bg_color': '#D9D9D9',
            'bottom': 2,  # Thicker bottom border (if needed)
            'text_wrap': True  # Wrap text if too long
        })
        header_format1 = workbook.add_format({
            'bold': True,
            'font_name': 'Times New Roman',
            'font_size': 10,
            'align': 'center',
            'valign': 'vcenter',
            'bg_color': '#D9D9D9',
            'text_wrap': True  # Wrap text if too long
        })
        header_format2 = workbook.add_format({
            'bold': True,
            'font_name': 'Times New Roman',
            'font_size': 10,
            'align': 'left',
            'valign': 'vcenter',
            'bg_color': '#D9D9D9',
            'bottom': 2,  # Thicker bottom border (if needed)
            'text_wrap': True  # Wrap text if too long
        })
        header_format3 = workbook.add_format({
            'bold': True,
            'font_name': 'Times New Roman',
            'font_size': 10,
            'align': 'left',
            'valign': 'vcenter',
            'bg_color': '#D9D9D9',
            'bottom': 2,  # Thicker bottom border (if needed)
            'text_wrap': True  # Wrap text if too long
        })
        cell_format1 = workbook.add_format({'font_name': 'Arial',
                                            'text_wrap': True,
                                            'valign': 'top',
                                            'font_size': 8, 'border': 1})
        cell_format = workbook.add_format({'font_name': 'Arial', 'font_size': 8, 'border': 1})
        currency_format1 = workbook.add_format({
            'bold': True,
            'font_name': 'Times New Roman',
            'valign': 'vcenter',
            'font_size': 10,
            'align': 'center',
            'bg_color': '#D9D9D9',
        })
        currency_format3 = workbook.add_format({
            'bold': True,
            'font_name': 'Times New Roman',
            'valign': 'vcenter',
            'font_size': 10,
            'align': 'center',
            'bg_color': '#D9D9D9',
        })
        currency_format = workbook.add_format({
            'num_format': '#,##0.00',
            'font_name': 'Arial',
            'font_size': 8,
            'border': 1,
            'align': 'center',
        })
        bold_currency_format = workbook.add_format({
            'num_format': '#,##0.00',
            'bold': True,
            'font_name': 'Times New Roman',
            'font_size': 10,
            'align': 'center',
            'valign': 'vcenter',
            'bg_color': '#D9D9D9',
            'bottom': 2,  # Thicker bottom border (if needed)
            'text_wrap': True  # Wrap text if too long
        })
        date_format = workbook.add_format(
            {'align': 'left', 'num_format': 'yyyy-mm-dd', 'color': '#797d7f', 'bg_color': 'white'})
        bold = workbook.add_format({'bold': True})
        bold_title = workbook.add_format({'bold': True, 'bg_color': 'white'})

        for record in self:

            worksheet = workbook.add_worksheet("Corporate Tax")
            no_bg = workbook.add_format({'bg_color': 'white'})
            col_max = worksheet.dim_colmax if worksheet.dim_colmax is not None else 15
            # ========== First Sheet ==========

            title_format_centered.set_border(0)
            for row in range(1, 40):
                for col in range(col_max + 1):  # Loop through all columns used
                    worksheet.write(row, col, '', no_bg)  # Writing empty content with no background

            worksheet.set_column('C:C', 35)
            worksheet.set_column('D:D', 20)
            worksheet.set_column('E:E', 20)
            worksheet.set_column('F:F', 20)

            worksheet.write('B1', "Corporate Tax", title_format_centered)
            worksheet.write('D1', "إقرار ضريبة الشركات  ", title_format_centered)
            worksheet.write("C2", "Ref:", bold_title)
            # worksheet.merge_range("D2:E2", record.vat_registration_id or "N/A", bold_title)
            worksheet.write("C3", "Date:", bold_title)
            worksheet.merge_range("D3:E3", record.start_date.strftime('%Y-%m-%d') if record.start_date else "N/A",
                                  date_format)
            worksheet.write("C5", "Legal Name in English:", bold_title)
            worksheet.merge_range("D5:E5", record.legal_name or "N/A", bold_title)

            worksheet.merge_range("B7:C7", "Name", header_format2)
            worksheet.write("D7", "Amount (AED)", header_format)

            row = 7
            start_data_row = row
            row += 1
            highlighted_types = (
                'gross_profit_loss', 'non_operating_expense', 'non_operating_revenue',
                'other_items', 'net_profit_loss','net_non_operating_expenses',
                'net_interest_income', 'net_gains_losses_on_disposal_of_assets'
            )
            highlighted_types2 = 'net_foreign_exchange_losses_gains'


            for line in record.corporate_tax_line:
                is_highlighted = line.line_type in highlighted_types
                is_highlighted_1 = line.line_type == highlighted_types2

                # Fixing the nested ternary structure
                format_text = header_format1 if is_highlighted else (
                    header_format2 if is_highlighted_1 else cell_format1)
                format_currency = currency_format1 if is_highlighted else ( header_format if is_highlighted_1 else currency_format)

                worksheet.merge_range(row, 1, row, 2, line.name, format_text)
                worksheet.write(row, 3, line.current_period, format_currency)
                row += 1
            row += 1
            worksheet.merge_range(row, 1, row, 2, "Net Corporate Tax ", header_format1)
            row += 1
            worksheet.write(row, 2, "Net Profit / Loss (AED)", bold)
            worksheet.write(row, 3, record.net_profit, bold_currency_format)
            row += 1
            worksheet.write(row, 2, "Total Calculate Corporate Tax", bold)
            worksheet.write(row, 3, record.total_corporate_tax_amount, bold_currency_format)

            # ========== Second Sheet ==========
            sheet_name = ("Comprehensive Tax")[:31]
            sheet = workbook.add_worksheet(sheet_name)

            no_bg1 = workbook.add_format({'bg_color': 'white'})
            col_max1 = sheet.dim_colmax if sheet.dim_colmax is not None else 15
            # ========== First Sheet ==========

            title_format_centered.set_border(0)
            for row in range(1, 40):
                for col in range(col_max1 + 1):  # Loop through all columns used
                    sheet.write(row, col, '', no_bg1)  # Writing empty content with no background

            sheet.set_column('C:C', 35)
            sheet.set_column('D:D', 20)
            sheet.set_column('E:E', 20)
            sheet.set_column('F:F', 20)

            sheet.write('B1', "Corporate Tax", title_format_centered)
            sheet.write('D1', "إقرار ضريبة الشركات  ", title_format_centered)
            sheet.write("C2", "Ref:", bold_title)
            # sheet.merge_range("D2:E2", record.vat_registration_id.name or "N/A", bold_title)
            sheet.write("C3", "Date:", bold_title)
            sheet.merge_range("D3:E3", record.start_date.strftime('%Y-%m-%d') if record.start_date else "N/A",
                                  date_format)
            sheet.write("C5", "Legal Name in English:", bold_title)
            sheet.merge_range("D5:E5", record.legal_name or "N/A", bold_title)

            sheet.merge_range("B7:C7", "Name", header_format2)
            sheet.write("D7", "Amount (AED)", header_format)

            highlighted_types3 = 'total_income_losses_comprehensive_tax_income'
            row = 8
            for lines in record.comprehensive_tax_line:
                is_highlighted = lines.comprehensive_type == highlighted_types3
                # Fixing the nested ternary structure
                format_text = header_format1 if is_highlighted else cell_format1
                format_currency = currency_format1 if is_highlighted  else currency_format

                sheet.merge_range(row, 1, row, 2, lines.name, format_text)
                sheet.write(row, 3, lines.current_period, format_currency)
                row += 1

            # ========== Second Sheet ==========
            sheet_name2 = (" Financial Position Tax ")[:31]
            sheet2 = workbook.add_worksheet(sheet_name2)

            no_bg2 = workbook.add_format({'bg_color': 'white'})
            col_max2 = sheet2.dim_colmax if sheet2.dim_colmax is not None else 15
            # ========== First Sheet ==========

            title_format_centered.set_border(0)
            for row in range(1, 40):
                for col in range(col_max2 + 1):  # Loop through all columns used
                    sheet2.write(row, col, '', no_bg2)  # Writing empty content with no background

            sheet2.set_column('C:C', 35)
            sheet2.set_column('D:D', 20)
            sheet2.set_column('E:E', 20)
            sheet2.set_column('F:F', 20)

            sheet2.write('B1', "Corporate Tax", title_format_centered)
            sheet2.write('D1', "إقرار ضريبة الشركات  ", title_format_centered)
            sheet2.write("C2", "Ref:", bold_title)
            # sheet2.merge_range("D2:E2", record.vat_registration_id.name or "N/A", bold_title)
            sheet2.write("C3", "Date:", bold_title)
            sheet2.merge_range("D3:E3", record.start_date.strftime('%Y-%m-%d') if record.start_date else "N/A",
                                  date_format)
            sheet2.write("C5", "Legal Name in English:", bold_title)
            sheet2.merge_range("D5:E5", record.legal_name or "N/A", bold_title)

            sheet2.merge_range("B7:C7", "Name", header_format2)
            sheet2.write("D7", "Amount (AED)", header_format)
            row = 8
            highlighted_types4 = (
                 'total_assets_current', 'total_non_current_assets',
                'total_assets',  'total_liabilities',
                 'total_equity','average_number_employees_period'
            )
            highlighted_types6 = (
                'assets', 'liabilities',
                'equity',
            )
            highlighted_types5 = 'total_equity_and_liabilities'

            for lines in record.financial_position_tax_line:
                # Fixing the nested ternary structure
                is_highlighted = lines.financial_position_type in highlighted_types4
                is_highlighted_2 = lines.financial_position_type in highlighted_types6
                is_highlighted_1 = lines.financial_position_type == highlighted_types5

                # Fixing the nested ternary structure
                format_text = header_format1 if is_highlighted else (
                    header_format2 if is_highlighted_1 else (header_format3 if is_highlighted_2 else  cell_format1))
                format_currency = currency_format1 if is_highlighted else (
                    header_format if is_highlighted_1 else (bold_currency_format if is_highlighted_2 else  currency_format))

                sheet2.merge_range(row, 1, row, 2, lines.name, format_text)
                sheet2.write(row, 3, lines.current_period, format_currency)
                row += 1

        workbook.close()
        output.seek(0)
        xlsx_data = output.read()

        file_name = f"Move_Lines_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

        attachment = self.env['ir.attachment'].create({
            'name': file_name,
            'type': 'binary',
            'datas': base64.b64encode(xlsx_data),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        })

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }

    @api.onchange('comprehensive_tax_line' ,'comprehensive_tax_line.current_period')
    def action_calculate_comprehensive_line(self):
        for record in self:
            total_i_reclassified_statement = 0
            total_income_reclassified = 0
            total_comprehensive_tax = 0
            total_profit = record.net_profit


            # Store lines to update later
            update_lines = {}

            for line in record.comprehensive_tax_line:
                # Accumulate totals
                if line.comprehensive_type == 'i_reclassified_statement':
                    total_i_reclassified_statement += line.current_period
                elif line.comprehensive_type == 'l_reclassified_statement':
                    total_i_reclassified_statement -= line.current_period
                elif line.comprehensive_type == 'income_reclassified_statement':
                    total_income_reclassified += line.current_period
                elif line.comprehensive_type == 'losses_reclassified_statement':
                    total_income_reclassified -= line.current_period
                elif line.comprehensive_type == 'comprehensive_tax_income':
                    total_comprehensive_tax += line.current_period
                elif line.comprehensive_type == 'losses_comprehensive_tax_income':
                    total_comprehensive_tax -= line.current_period

                # Cache lines to update later
                if line.comprehensive_type == 'total_income_losses_comprehensive_tax_income':
                    update_lines[line.comprehensive_type] = line

            if 'total_income_losses_comprehensive_tax_income' in update_lines:
                total_comprehensive = total_profit + total_comprehensive_tax + total_i_reclassified_statement + total_income_reclassified
                update_lines['total_income_losses_comprehensive_tax_income'].write({
                    'current_period': total_comprehensive
                })

    def action_auto_comprehensive_line(self):
        for record in self:
            total_i_reclassified_statement = 0
            total_income_reclassified = 0
            total_comprehensive_tax = 0
            total_profit = record.net_profit
            total_comprehensive = total_profit + total_comprehensive_tax + total_i_reclassified_statement + total_income_reclassified

            # Store lines to update later
            update_lines = {}

            for line in record.comprehensive_tax_line:
                # Accumulate totals
                if line.comprehensive_type == 'i_reclassified_statement':
                    total_i_reclassified_statement += line.current_period
                elif line.comprehensive_type == 'l_reclassified_statement':
                    total_i_reclassified_statement -= line.current_period
                elif line.comprehensive_type == 'income_reclassified_statement':
                    total_income_reclassified += line.current_period
                elif line.comprehensive_type == 'losses_reclassified_statement':
                    total_income_reclassified -= line.current_period
                elif line.comprehensive_type == 'comprehensive_tax_income':
                    total_comprehensive_tax += line.current_period
                elif line.comprehensive_type == 'losses_comprehensive_tax_income':
                    total_comprehensive_tax -= line.current_period

                # Cache lines to update later
                if line.comprehensive_type == 'total_income_losses_comprehensive_tax_income':
                    update_lines[line.comprehensive_type] = line

            if 'total_income_losses_comprehensive_tax_income' in update_lines:
                update_lines['total_income_losses_comprehensive_tax_income'].write({
                    'current_period': total_comprehensive
                })


    def action_calculate_line_auto(self):
        for record in self:
            total_income_expenses = 0
            total_non_operating_expenses = 0
            total_non_operating_revenue = 0
            total_interest = 0
            total_gains = 0
            total_foreign = 0

            # Store lines to update later
            update_lines = {}

            for line in record.corporate_tax_line:
                # Accumulate totals
                if line.line_type == 'operating_revenue':
                    total_income_expenses += line.current_period
                elif line.line_type == 'expenditure_incurred_in_deriving':
                    total_income_expenses -= line.current_period
                elif line.line_type in (
                        'salaries_wages_and_related',
                        'depreciation_and_amortisation', 'fines_and_penalties',
                        'donations', 'client_entertainment_expenses', 'other_expenses'):
                    total_non_operating_expenses += line.current_period
                elif line.line_type in ('dividends_received', 'other_non_operating_revenue'):
                    total_non_operating_revenue += line.current_period
                elif line.line_type in ('interest_income', 'interest_expenses'):
                    total_interest += line.current_period
                elif line.line_type == 'gains_on_disposal_of_assets':
                    total_gains += line.current_period
                elif line.line_type == 'losses_on_disposal_of_assets':
                    total_gains -= line.current_period
                elif line.line_type == 'foreign_exchange_gains':
                    total_foreign += line.current_period
                elif line.line_type == 'foreign_exchange_losses':
                    total_foreign -= line.current_period

                # Cache lines to update later
                if line.line_type in (
                        'gross_profit_loss',
                        'net_non_operating_expenses',
                        'net_interest_income',
                        'net_gains_losses_on_disposal_of_assets',
                        'net_foreign_exchange_losses_gains',
                        'net_profit_loss'):
                    update_lines[line.line_type] = line

            # Perform updates
            if 'gross_profit_loss' in update_lines:
                update_lines['gross_profit_loss'].write({
                    'current_period': total_income_expenses
                })
            if 'net_non_operating_expenses' in update_lines:
                update_lines['net_non_operating_expenses'].write({
                    'current_period': total_non_operating_expenses
                })
            if 'net_interest_income' in update_lines:
                update_lines['net_interest_income'].write({
                    'current_period': total_interest
                })
            if 'net_gains_losses_on_disposal_of_assets' in update_lines:
                update_lines['net_gains_losses_on_disposal_of_assets'].write({
                    'current_period': total_gains
                })
            if 'net_foreign_exchange_losses_gains' in update_lines:
                update_lines['net_foreign_exchange_losses_gains'].write({
                    'current_period': total_foreign
                })
            income_total =  (
                    total_income_expenses - total_non_operating_expenses +
                    total_non_operating_revenue + total_interest + total_gains + total_foreign
            )
            record.net_profit = income_total
            if 'net_profit_loss' in update_lines:

                update_lines['net_profit_loss'].write({
                    'current_period': income_total
                })

            if income_total > 375000:
                record.income_total = income_total
                record.total_corporate_tax_amount = (income_total - 375000) * 0.09
            else:
                record.income_total = income_total
                record.total_corporate_tax_amount = 0.0

    def generate_qr_code(self):
        for rec in self:
            if qrcode and base64:
                qr = qrcode.QRCode(
                    version=1,
                    error_correction=qrcode.constants.ERROR_CORRECT_L,
                    box_size=3,
                    border=4,
                )
                qr.add_data("Corporate Tax : ")
                qr.add_data(rec.name)
                qr.add_data("Legal Name : ")
                qr.add_data(rec.legal_name)
                qr.make(fit=True)
                img = qr.make_image()
                temp = BytesIO()
                img.save(temp, format="PNG")
                qr_image = base64.b64encode(temp.getvalue())
                rec.update({'qr_code': qr_image})

    def _compute_current_datetime(self):
        for record in self:
            record.current_datetime = fields.Datetime.now().strftime("%A, %d %B %Y")

    @api.depends('start_date', 'end_date')
    def _compute_income_balance(self):
        for record in self:
            if not record.start_date or not record.end_date:
                record.income_total = 0.0
                record.income = 0.0
                record.other_income = 0.0
                record.expense = 0.0
                record.other_expense = 0.0
                record.total_corporate_tax = 0.0
                continue

            start_date = record.start_date.strftime('%Y-%m-%d')
            end_date = record.end_date.strftime('%Y-%m-%d')

            income_and_expense_accounts = self.env['account.account'].search([
                ('account_type', '=', 'income')
            ])
            other_income = self.env['account.account'].search([
                ('account_type', '=', 'income_other')
            ])
            expense_direct_cost_accounts = self.env['account.account'].search([
                ('account_type', '=', 'expense_direct_cost')
            ])
            expense = self.env['account.account'].search([
                ('account_type', '=', 'expense')
            ])

            total_income_and_expense = 0.0
            other = 0.0
            total_expense_direct_cost = 0.0
            exp = 0.0


            for account in income_and_expense_accounts:
                lines = self.env['account.move.line'].search([
                    ('account_id', '=', account.id),
                    ('date', '>=', start_date),
                    ('date', '<=', end_date)
                ])
                for line in lines:
                    total_income_and_expense += line.debit - line.credit

            for account in other_income:
                lines = self.env['account.move.line'].search([
                    ('account_id', '=', account.id),
                    ('date', '>=', start_date),
                    ('date', '<=', end_date)
                ])
                for line in lines:
                    other += line.debit - line.credit

            for account in expense:
                lines = self.env['account.move.line'].search([
                    ('account_id', '=', account.id),
                    ('date', '>=', start_date),
                    ('date', '<=', end_date)
                ])
                for line in lines:
                    exp += line.debit - line.credit

            for account in expense_direct_cost_accounts:
                lines = self.env['account.move.line'].search([
                    ('account_id', '=', account.id),
                    ('date', '>=', start_date),
                    ('date', '<=', end_date)
                ])
                for line in lines:
                    total_expense_direct_cost += line.debit - line.credit


            income_total = (-(total_income_and_expense + other)) - (total_expense_direct_cost + exp)

            record.income = -(total_income_and_expense)
            record.other_income = other
            record.expense = total_expense_direct_cost
            record.other_expense = exp

            if income_total > 375000:
                record.income_total = income_total
                record.total_corporate_tax = (income_total - 375000) * 0.09
            else:
                record.income_total = income_total
                record.total_corporate_tax = 0.0

    def set_to_draft(self):
        self.status = 'draft'

    def set_to_done(self):
        self.status = 'done'

    def create(self, vals_list):
        if vals_list.get('name', _('New')) == _('New'):
            sequence_code = 'corporate.tax'
            corporate_tax = self.env['ir.sequence'].next_by_code(sequence_code) or _('New')
            vals_list['name'] = f"{corporate_tax}/{fields.Date.today().strftime('%Y/%m/%d')}"
        res = super(CorporateTax, self).create(vals_list)
        res.action_create_corporate_line()

        return res



class CorporateTaxLine(models.Model):
    _name = 'corporate.tax.line'
    _description = 'Corporate Tax Line'

    corporate_id = fields.Many2one(
        comodel_name='corporate.tax',
        string='corporate',
        required=False , readonly=True )
    sequence = fields.Integer(string="Sequence", default=1)

    start_date = fields.Date(string="Start Date", related='corporate_id.start_date')
    end_date = fields.Date(string="End Date", related='corporate_id.end_date')

    name = fields.Char(string="Name")
    seq = fields.Integer(string="seq")

    type_style = fields.Selection([
        ('line', 'Main Line'),
        ('subline', 'Sub Line'),
    ], default='subline')

    display_type = fields.Selection(
        selection=[
            ('line_section', "Section"),
            ('line_sub', "Sub Section "),
        ],
        default=False)

    currency_id = fields.Many2one(
        'res.currency',
        string="Currency",
        required=True,
        default=lambda self: self.env.company.currency_id
    )

    current_period = fields.Monetary(
        string='Current Period',
        required=False,
        currency_field='currency_id',
    )

    line_type = fields.Selection(
        selection=[
            ('operating_revenue', 'Operating Revenue (AED)'),
            ('expenditure_incurred_in_deriving', 'Expenditure Incurred In Deriving Operating Revenue (AED)'),
            ('gross_profit_loss', 'Gross Profit Loss (AED)'),
            ('non_operating_expense', 'Non Operating Expense (AED)'),
            ('salaries_wages_and_related', 'Salaries , Wages And Related (AED)'),
            ('depreciation_and_amortisation', 'Depreciation And Amortisation (AED)'),
            ('fines_and_penalties', 'Fines And Penalties (AED)'),
            ('Donations', 'Donations (AED)'),
            ('client_entertainment_expenses', 'Client Entertainment Expenses (AED)'),
            ('other_expenses', 'Others Expenses (AED)'),
            ('net_non_operating_expenses', 'Non-Operating Expenses (Excluding other Items Listed Below) (AED)'),
            ('non_operating_revenue', 'Non Operating Revenue'),
            ('dividends_received', 'Dividends Received (AED)'),
            ('other_non_operating_revenue', 'Other Non Operating Revenue (AED)'),
            ('other_items', 'other Items (AED)'),
            ('interest_income', 'Interest Income (AED)'),
            ('interest_expenses', 'Interest Expenses (AED)'),
            ('net_interest_income', 'Net Interest Income (Expenses) (AED)'),
            ('gains_on_disposal_of_assets', 'Gains On Disposal of Assets (AED)'),
            ('losses_on_disposal_of_assets', 'Losses On Disposal of Assets (AED)'),
            ('net_gains_losses_on_disposal_of_assets', 'Net Gains /Losses On Disposal of Assets (AED)'),
            ('foreign_exchange_gains', 'Foreign Exchange Gains (AED)'),
            ('foreign_exchange_losses', 'Foreign Exchange Losses (AED)'),
            ('net_foreign_exchange_losses_gains', 'Net Gains / (Losses) Foreign Exchange (AED)'),
            ('net_profit_loss', 'Net Profit / Loss (AED)'),
        ]
        , string="Line Type",
    )

    type = fields.Selection(
        selection=[
            ("asset_receivable", "Receivable"),
            ("asset_cash", "Bank and Cash"),
            ("asset_current", "Current Assets"),
            ("asset_non_current", "Non-current Assets"),
            ("asset_prepayments", "Prepayments"),
            ("asset_fixed", "Fixed Assets"),
            ("liability_payable", "Payable"),
            ("liability_credit_card", "Credit Card"),
            ("liability_current", "Current Liabilities"),
            ("liability_non_current", "Non-current Liabilities"),
            ("equity", "Equity"),
            ("equity_unaffected", "Current Year Earnings"),
            ("income", "Income"),
            ("income_other", "Other Income"),
            ("expense", "Expenses"),
            ("expense_depreciation", "Depreciation"),
            ("expense_direct_cost", "Cost of Revenue"),
            ("off_balance", "Off-Balance Sheet"),
            ("revenue", "Revenue"),
        ],
        string="Type",
        help="These types are defined according to your country. The type contains more information " \
             "about the account and its specificities."
    )

    account_id = fields.Many2many(
        comodel_name='account.account',
        string='Account',
        required=False,
    )

    @api.onchange('account_id')
    def compute_onchange_method(self):
        for record in self:
            amount = 0.0  # Ensure float
            # Extract origin IDs for NewId (unsaved) accounts
            origin_ids = [acc._origin.id for acc in record.account_id if not acc.id and acc._origin]
            if origin_ids:
                # Search all related account move lines in one query
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', origin_ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)
            elif record.account_id and not origin_ids:
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', record.account_id.ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)

                # Aggregate amount

            # Update the record with the computed amount
            record.write({
                'current_period': abs(amount),
            })

    def action_create_update_method(self):
        for record in self:
            amount = 0.0  # Ensure float
            # Extract origin IDs for NewId (unsaved) accounts
            origin_ids = [acc._origin.id for acc in record.account_id if not acc.id and acc._origin]
            if origin_ids:
                # Search all related account move lines in one query
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', origin_ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)
            elif record.account_id and not  origin_ids :
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', record.account_id.ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)

                # Aggregate amount


            # Update the record with the computed amount
            record.write({
                'current_period': abs(amount),
            })

    @api.onchange('line_type')
    def compute_name_use_type(self):
        selection = dict(self.fields_get(allfields=['line_type'])['line_type']['selection'])
        for record in self:
            record.name = selection.get(record.line_type, '')

    @api.onchange('line_type')
    def compute_name_account(self):
        for record in self:
            if record.line_type == 'operating_revenue':
                income_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'income')
                ])
                record.account_id = [(6, 0, income_accounts.ids)]
            if record.line_type ==  'expenditure_incurred_in_deriving':
                expense = self.env['account.account'].search([
                    ('account_type', '=', 'expense')
                ])
                record.account_id = [(6, 0, expense.ids)]
            if record.line_type == 'other_expenses':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'expense_direct_cost')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            else:
                record.account_id = [(5, 0, 0)]



class ComprehensiveTaxLine(models.Model):
    _name = 'comprehensive.tax.line'
    _description = 'Statement of Other Comprehensive Income'

    corporate_id = fields.Many2one(
        comodel_name='corporate.tax',
        string='corporate',
        required=False , readonly=True )
    sequence = fields.Integer(string="Sequence", default=1)

    start_date = fields.Date(string="Start Date", related='corporate_id.start_date')
    end_date = fields.Date(string="End Date", related='corporate_id.end_date')

    name = fields.Char(string="Name")
    seq = fields.Integer(string="seq")

    display_type = fields.Selection(
        selection=[
            ('line_section', "Section"),
            ('line_sub', "Sub Section "),
        ],
        default=False)

    currency_id = fields.Many2one(
        'res.currency',
        string="Currency",
        required=True,
        default=lambda self: self.env.company.currency_id
    )

    current_period = fields.Monetary(
        string='Current Period',
        required=False,
        currency_field='currency_id',
    )

    comprehensive_type = fields.Selection(
        selection=[
            ('i_reclassified_statement', 'Income that will not be reclassified to the income statement (AED)'),
            ('l_reclassified_statement', 'Losses that will not be reclassified to the income statement (AED)'),
            ('income_reclassified_statement', 'Income that may be reclassified to the income statement (AED)'),
            ('losses_reclassified_statement', 'Losses that may be reclassified to the  income statement (AED)'),
            ('comprehensive_tax_income', 'Other income reported in other comprehensive income for the year, net of tax  (AED)'),
            ('losses_comprehensive_tax_income', 'Other losses reported in other comprehensive income for the year, net of tax  (AED)'),
            ('total_income_losses_comprehensive_tax_income', 'Total comprehensive income for the year  (AED)'),
        ]
        , string="Line Type",
    )

    account_id = fields.Many2many(
        comodel_name='account.account',
        string='Account',
        required=False,
    )

    @api.onchange('account_id')
    def compute_onchange_method(self):
        for record in self:
            amount = 0.0  # Ensure float
            # Extract origin IDs for NewId (unsaved) accounts
            origin_ids = [acc._origin.id for acc in record.account_id if not acc.id and acc._origin]
            if origin_ids:
                # Search all related account move lines in one query
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', origin_ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)
            elif record.account_id and not origin_ids:
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', record.account_id.ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)

            # Update the record with the computed amount
            record.write({
                'current_period': abs(amount),
            })

    def action_create_update_method(self):
        for record in self:
            amount = 0.0  # Ensure float
            # Extract origin IDs for NewId (unsaved) accounts
            origin_ids = [acc._origin.id for acc in record.account_id if not acc.id and acc._origin]
            if origin_ids:
                # Search all related account move lines in one query
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', origin_ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)
            elif record.account_id and not  origin_ids :
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', record.account_id.ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)

            # Update the record with the computed amount
            record.write({
                'current_period': abs(amount),
            })

    @api.onchange('comprehensive_type')
    def compute_name_use_type(self):
        selection = dict(self.fields_get(allfields=['comprehensive_type'])['comprehensive_type']['selection'])
        for record in self:
            record.name = selection.get(record.comprehensive_type, '')

    @api.onchange('comprehensive_type')
    def compute_name_account(self):
        for record in self:
            if record.comprehensive_type == 'i_reclassified_statement':
                income_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'income')
                ])
                record.account_id = [(6, 0, income_accounts.ids)]
            if record.comprehensive_type ==  'l_reclassified_statement':
                expense = self.env['account.account'].search([
                    ('account_type', '=', 'expense')
                ])
                record.account_id = [(6, 0, expense.ids)]
            if record.comprehensive_type == 'income_reclassified_statement':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'expense_direct_cost')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            if record.comprehensive_type == 'losses_reclassified_statement':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'expense_direct_cost')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            if record.comprehensive_type == 'comprehensive_tax_income':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'expense_direct_cost')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            if record.comprehensive_type == 'comprehensive_tax_income':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'expense_direct_cost')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            else:
                record.account_id = [(5, 0, 0)]



class FinancialPositionTaxLine(models.Model):
    _name = 'financial_position.tax.line'
    _description = 'Statement of Financial Position'

    corporate_id = fields.Many2one(
        comodel_name='corporate.tax',
        string='corporate',
        required=False , readonly=True )
    level = fields.Integer(string="Level", default=1)

    sequence = fields.Integer(string="Sequence", default=1)

    start_date = fields.Date(string="Start Date", related='corporate_id.start_date')
    end_date = fields.Date(string="End Date", related='corporate_id.end_date')

    name = fields.Char(string="Name")
    seq = fields.Integer(string="seq")

    display_type = fields.Selection(
        selection=[
            ('line_section', "Section"),
            ('line_sub', "Sub Section "),
        ],
        default=False)

    currency_id = fields.Many2one(
        'res.currency',
        string="Currency",
        required=True,
        default=lambda self: self.env.company.currency_id
    )

    current_period = fields.Monetary(
        string='Current Period',
        required=False,
        currency_field='currency_id',
    )

    financial_position_type = fields.Selection(
        selection=[
            ('assets', 'Assets'),
            ('assets_current', 'Current Assets (AED)'),
            ('total_assets_current', 'Total current assets (AED)'),
            ('non_current_assets', 'Non-current Assets'),
            ('Property_plant_and_equipment', 'Property, plant and equipment (AED)'),
            ('intangible_assets', 'Intangible assets (AED)'),
            ('financial_assets', 'Financial assets (AED)'),
            ('other_non_current_assets', 'Other non-current assets (AED)'),
            ('total_non_current_assets', 'Total non-current assets (AED)'),
            ('total_assets', 'Total assets (AED)'),
            ('liabilities', 'Liabilities'),
            ('total_current_liabilities', 'Total current liabilities (AED)'),
            ('total_non_current_liabilities', 'Total non-current liabilities (AED)'),
            ('total_liabilities', 'Total liabilities (AED)'),
            ('equity', 'Equity'),
            ('share_capital', 'Share capital (AED)'),
            ('retained_earnings', 'Retained earnings (AED)'),
            ('other_equity', 'Other equity (AED)'),
            ('total_equity', 'Total equity  (AED)'),
            ('total_equity_and_liabilities', 'Total equity and liabilities  (AED)'),
            ('average_number_employees_period', 'Average number of employees during the Tax Period'),
        ]
        , string="Line Type",
    )

    account_id = fields.Many2many(
        comodel_name='account.account',
        string='Account',
        required=False,
    )

    @api.onchange('account_id')
    def compute_onchange_method(self):
        for record in self:
            amount = 0.0  # Ensure float
            # Extract origin IDs for NewId (unsaved) accounts
            origin_ids = [acc._origin.id for acc in record.account_id if not acc.id and acc._origin]
            if origin_ids:
                # Search all related account move lines in one query
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', origin_ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)
            elif record.account_id and not origin_ids:
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', record.account_id.ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)

            # Update the record with the computed amount
            record.write({
                'current_period': abs(amount),
            })

    def action_create_update_method(self):
        for record in self:
            amount = 0.0  # Ensure float
            # Extract origin IDs for NewId (unsaved) accounts
            origin_ids = [acc._origin.id for acc in record.account_id if not acc.id and acc._origin]
            if origin_ids:
                # Search all related account move lines in one query
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', origin_ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)
            elif record.account_id and not  origin_ids :
                lines = self.env['account.move.line'].search([
                    ('account_id', 'in', record.account_id.ids),
                    ('date', '>=', record.start_date),
                    ('date', '<=', record.end_date),
                ])
                amount = sum(line.debit - line.credit for line in lines)

            # Update the record with the computed amount
            record.write({
                'current_period': abs(amount),
            })

    @api.onchange('financial_position_type')
    def compute_name_use_type(self):
        selection = dict(self.fields_get(allfields=['financial_position_type'])['financial_position_type']['selection'])
        for record in self:
            record.name = selection.get(record.financial_position_type, '')

    @api.onchange('financial_position_type')
    def compute_name_account(self):
        for record in self:
            if record.financial_position_type == 'assets_current':
                income_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'asset_current')
                ])
                record.account_id = [(6, 0, income_accounts.ids)]
            if record.financial_position_type ==  'non_current_assets':
                expense = self.env['account.account'].search([
                    ('account_type', '=', 'asset_non_current')
                ])
                record.account_id = [(6, 0, expense.ids)]
            if record.financial_position_type == 'total_current_liabilities':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'liability_current')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            if record.financial_position_type == 'total_non_current_liabilities':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'liability_non_current')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            if record.financial_position_type == 'other_equity':
                expense_direct_cost_accounts = self.env['account.account'].search([
                    ('account_type', '=', 'equity')
                ])
                record.account_id = [(6, 0, expense_direct_cost_accounts.ids)]
            else:
                record.account_id = [(5, 0, 0)]



