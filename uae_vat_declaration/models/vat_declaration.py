import re
from email.policy import default

from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from dateutil.relativedelta import relativedelta
from datetime import datetime, date, timedelta
from odoo.http import content_disposition, request
import io
import xlsxwriter
import qrcode
import base64
from io import BytesIO
from xlsxwriter import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tools import date_utils


class VatDeclarationLine(models.Model):
    _name = 'vat.declaration.line'
    _description = 'VAT Declaration Line'

    declaration_id = fields.Many2one('vat.declaration', string='VAT Declaration', required=True)
    line_type = fields.Selection([
        ('sale', 'Sales'),
        ('purchase', 'Purchase'),
        ('none', 'None')
    ], string='Line Type' ,store=True, related="tax_id.type_tax_use")

    sequence = fields.Integer(string="Sequence", default=10)
    display_type = fields.Selection(
        selection=[
            ('line_section', "Section"),
            ('line_sub', "Sub Section "),
        ],
        default=False)

    tax_id = fields.Many2one('account.tax', string='Tax', required=True)
    # number = fields.Integer(
    #     string='Number',  relates='tax_id.number',
    #     required=False)
    description_eng_arabic = fields.Text(string='Description', compute='_compute_name_arabic_english', store=True, readonly=True)
    description = fields.Char(string='Description', related='tax_id.description', readonly=True)
    description_in_arabic = fields.Char(string='Description in Arabic',related='tax_id.description_in_arabic')
    # numbers = fields.Char(string='Numbers' ,related='tax_id.numbers')
    amount = fields.Float(string='Amount', compute='_compute_tax_amount', store=True, readonly=False, recursive=True)
    taxamount = fields.Float(string='Tax Amount', compute='_compute_tax_amount', store=True, readonly=False,
                             recursive=True)
    adjustment = fields.Float(string='Adjustment', default="0.0")

    move_line_ids = fields.Many2many('account.move.line', string="Related Move Lines", compute="_compute_tax_amount", store=False)

    def _sql_from_amls_one(self, start_date, end_date):
        sql = """
            SELECT
                "account_move_line".tax_line_id,
                COALESCE(SUM("account_move_line".debit - "account_move_line".credit), 0),
                STRING_AGG("account_move_line".id::text, ',') AS aml_ids
            FROM %s
            WHERE %s
                AND "account_move_line".tax_line_id IS NOT NULL
                AND "account_move_line".date >= %s
                AND "account_move_line".date <= %s
            GROUP BY "account_move_line".tax_line_id
        """
        return sql

    def _sql_from_amls_two(self, start_date, end_date):
        sql = """SELECT r.account_tax_id,
                 COALESCE(SUM("account_move_line".debit - "account_move_line".credit), 0)
                 FROM %s
                 INNER JOIN account_move_line_account_tax_rel r ON ("account_move_line".id = r.account_move_line_id)
                 INNER JOIN account_tax t ON (r.account_tax_id = t.id)
                 WHERE %s AND "account_move_line".date >= %s AND "account_move_line".date <= %s
                 GROUP BY r.account_tax_id"""
        return sql

    @api.depends('declaration_id.vat_sales_outputs.amount', 'declaration_id.vat_expenses_inputs.amount',
                 'declaration_id.vat_sales_outputs.taxamount', 'declaration_id.vat_expenses_inputs.taxamount')
    def _compute_tax_amount(self):
        for record in self:
            if not record.declaration_id:
                continue

            start_date = record.declaration_id.date_from
            end_date = record.declaration_id.date_to

            if not start_date or not end_date:
                continue


            taxes = {line.tax_id.id: {'taxamount': 0.0, 'amount': 0.0, 'tax_line_ids': []} for line in self if line.tax_id}



            tables, where_clause, where_params = self.env['account.move.line']._query_get()
            where_params += [start_date, end_date]



            sql1 = self._sql_from_amls_one(start_date, end_date) % (tables, where_clause, '%s', '%s')
            self.env.cr.execute(sql1, where_params)
            results = self.env.cr.fetchall()



            for tax_line_id, tax_amount, aml_ids_str in results:
                if tax_line_id in taxes:
                    taxes[tax_line_id]['taxamount'] = abs(tax_amount)
                    if aml_ids_str:
                        taxes[tax_line_id]['tax_line_ids'] = [int(x) for x in aml_ids_str.split(',')]



            sql2 = self._sql_from_amls_two(start_date, end_date) % (tables, where_clause, '%s', '%s')
            self.env.cr.execute(sql2, where_params)
            results = self.env.cr.fetchall()


            for account_tax_id, net_amount in results:
                if account_tax_id in taxes:
                    taxes[account_tax_id]['amount'] = abs(net_amount)




            for line in self:
                if line.tax_id.id in taxes:
                    tax_info = taxes[line.tax_id.id]
                    line.amount = tax_info['amount']
                    line.taxamount = tax_info['taxamount']
                    line.move_line_ids = [(6, 0, tax_info['tax_line_ids'])]
                else:
                    line.amount = 0.0
                    line.taxamount = 0.0
                    line.move_line_ids = [(5, 0, 0)]  # Clear field

    @api.depends('tax_id.description', 'tax_id.description_in_arabic')
    def _compute_name_arabic_english(self):
        for line in self:
            line.description_eng_arabic = f"{ line.description} \n {line.description_in_arabic}"

    def action_print_excel(self):
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})

        # Formats
        title_format = workbook.add_format({'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'center'})
        title_format_sub = workbook.add_format({'bold': True, 'font_name': 'Arial', 'font_size': 16, 'align': 'left'})
        subtitle_format = workbook.add_format({'font_name': 'Arial', 'font_size': 14, 'align': 'left'})
        header_format = workbook.add_format({
            'bold': True, 'font_name': 'Arial', 'font_size': 12, 'align': 'center',
            'bg_color': '#D3D3D3', 'border': 1})
        cell_format = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'border': 1})
        currency_format = workbook.add_format({
            'num_format': '#,##0.00 "AED"',
            'font_name': 'Arial',
            'font_size': 10,
            'border': 1,
            'align': 'center',
        })

        for record in self:
            sheet_name = (record.declaration_id.name or 'Report')[:31]
            sheet = workbook.add_worksheet(sheet_name)

            # Set column widths (starting from B, so indexes are shifted)
            sheet.set_column('B:B', 15)  # Date
            sheet.set_column('C:C', 25)  # Move Line Name
            sheet.set_column('D:D', 20)  # Entry Number
            sheet.set_column('E:E', 25)  # Partner
            sheet.set_column('F:F', 20)  # Journal
            sheet.set_column('G:G', 25)  # Account
            sheet.set_column('H:H', 20)  # Tax amount
            sheet.set_column('I:I', 20)  # Total amount
            sheet.set_column('J:J', 20)  # Total amount

            sheet.freeze_panes(7, 0)  # Freezes everything above row 7


            row = 4
            # Title Section
            sheet.merge_range('B2:E2', 'Vat Declaration Details', title_format)
            # Write header starting at col=1 (column B)
            row += 3
            headers = ['Date', 'Tax Description', 'Entry Number', 'Partner', 'Journal', 'Account','Amount', 'Tax ',
                       'Total']
            for col, header in enumerate(headers, start=1):
                sheet.write(row, col, header, header_format)

            # Write data starting from col=1 (column B)
            row += 1
            for line in record.move_line_ids:
                sheet.write(row, 1, str(line.date) if line.date else '', cell_format)
                sheet.write(row, 2, line.name or '', cell_format)
                sheet.write(row, 3, line.move_name or '', cell_format)
                sheet.write(row, 4, line.partner_id.name or '', cell_format)
                sheet.write(row, 5, line.journal_id.name or '', cell_format)
                sheet.write(row, 6, line.account_id.name or '', cell_format)
                amount = line.debit if line.debit else line.credit
                sheet.write(row, 7, line.tax_base_amount or 0.0, currency_format)
                sheet.write(row, 8, line.debit if line.debit else line.credit, currency_format)
                sheet.write(row, 9, (line.tax_base_amount or 0.0) + (amount or 0.0), currency_format)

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

    def action_print_pdf(self):
        return self.env.ref('uae_vat_declaration.report_vat_declaration_pdf').report_action(self)


    def action_open_move_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Account Move Lines',
            'view_mode': 'tree,form',
            'res_model': 'account.move.line',
            'domain': [('id', 'in', self.move_line_ids.ids)],
            'target': 'current',
        }

    @api.onchange('amount')
    def _onchange_amount(self):
        pass


class VatDeclaration(models.Model):
    _name = 'vat.declaration'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'VAT Declaration 201'

    name = fields.Char(string='Reference', readonly=True, copy=False, default=lambda self: _('New'), unique=True)
    date_from = fields.Date(string='From Date')
    date_to = fields.Date(string='To Date')
    vat_registration_id = fields.Many2one('vat.registration', string='VAT', required=True,
                                          domain="[('tax_type', '=', 'vat')]")
    trn = fields.Char(string='TRN', related='vat_registration_id.company_vat', readonly=True, store=True)
    due_date = fields.Date(string='Due Date')
    legal_name = fields.Char(string='Legal Name of Entity', related='vat_registration_id.legal_name_english',
                             readonly=True, store=True)
    signatore_id = fields.Many2one('authorised.signatory', string="Authorised Signatory")

    basic_rate_supplies_emirate = fields.Many2one(
        related='vat_registration_id.basic_rate_supplies_emirate',
        string='The supplies subject to the basic rate in',
        readonly=True
    )

    vat_sales_outputs = fields.One2many('vat.declaration.line', 'declaration_id', string='VAT Sales and Expenses' ,order="line_type, id")
    vat_expenses_inputs = fields.One2many('vat.declaration.line', 'declaration_id', string='VAT Expenses and Inputs')
    total_sales = fields.Float(string='Total Sales', compute='_compute_totals', store=True)
    total_sales_vat = fields.Float(string='Total Sales VAT', compute='_compute_totals', store=True)
    total_purchase = fields.Float(compute="_compute_totals", string="Total Purchase", store=True)
    total_purchase_vat = fields.Float(compute="_compute_totals", string="Total Purchase VAT", store=True)
    total_expenses = fields.Float(string='Total Expenses', compute='_compute_totals', store=True)
    total_expenses_vat = fields.Float(string='Total Expenses VAT', compute='_compute_totals', store=True)
    # net_vat = fields.Float(string='Net VAT Due', compute='_compute_totals', store=True)
    effective_reg_date = fields.Date(string='Effective Regesrtation Date',
                                     related='vat_registration_id.effective_reg_date', store=True, readonly=True)

    tax_id = fields.Many2one('account.tax', string="Tax")

    status = fields.Selection([('draft', 'Draft'), ('done', 'Done')], string='Status', default='draft')

    q_dates = fields.Selection([
        ('q1', 'Q1 Date'),
        ('q2', 'Q2 Date'),
        ('q3', 'Q3 Date'),
        ('q4', 'Q4 Date')
    ], string='Quarter Dates')

    line_type1 = fields.Selection([
        ('sale', 'Sales'),
        ('purchase', 'Purchase'),
        ('none', 'All')
    ], string='Line Type' , default='sale')

    line_type2 = fields.Selection([
        ('sale', 'Sales'),
        ('purchase', 'Purchase'),
        ('none', 'All')
    ], string='Line Type' , default='purchase')

    current_datetime = fields.Char(string="Current Date and Time", compute="_compute_current_datetime")

    qr_code = fields.Binary("QR Code", compute="generate_qr_code")

    def generate_qr_code(self):
        for rec in self:
            if qrcode and base64:
                qr = qrcode.QRCode(
                    version=1,
                    error_correction=qrcode.constants.ERROR_CORRECT_L,
                    box_size=3,
                    border=4,
                )
                qr.add_data("Name : ")
                qr.add_data(rec.name)
                qr.add_data("Legal Name : ")
                qr.add_data(rec.legal_name)
                qr.make(fit=True)
                img = qr.make_image()
                temp = BytesIO()
                img.save(temp, format="PNG")
                qr_image = base64.b64encode(temp.getvalue())
                rec.update({'qr_code': qr_image})

    @api.depends('vat_sales_outputs')
    def _compute_totals(self):
        for record in self:
            sales_lines = record.vat_sales_outputs.filtered(lambda line: line.line_type == 'sale')
            record.total_sales = sum(sales_lines.mapped('amount'))
            record.total_sales_vat = sum(sales_lines.mapped('taxamount'))

            purchase_lines = record.vat_sales_outputs.filtered(lambda line: line.line_type == 'purchase')
            record.total_purchase = sum(purchase_lines.mapped('amount'))
            record.total_purchase_vat = sum(purchase_lines.mapped('taxamount'))

    def set_to_draft(self):
        self.status = 'draft'

    def set_to_done(self):
        self.status = 'done'

    def _compute_current_datetime(self):
        for record in self:
            record.current_datetime = fields.Datetime.now().strftime("%A, %d %B %Y")

    @api.model
    def create(self, vals):
        if vals.get('name', _('New')) == _('New'):
            sequence_code = 'vat.declaration'
            trn_sequence = self.env['ir.sequence'].next_by_code(sequence_code) or _('New')
            vals['name'] = f"{trn_sequence}/{fields.Date.today().strftime('%Y/%m/%d')}"

        record = super(VatDeclaration, self).create(vals)
        if not record.vat_sales_outputs:
            record.with_context(skip_generate_lines=True)._generate_lines()
        return record

    def write(self, vals):
        if not self.env.context.get('skip_generate_lines') and not self.vat_sales_outputs:
            self.with_context(skip_generate_lines=True)._generate_lines()
        return super(VatDeclaration, self).write(vals)

    def _generate_lines(self):
        existing_tax_ids = self.vat_sales_outputs.mapped('tax_id').ids
        vat_sales_lines = []

        for tax in self.env['account.tax'].search([]):
            if tax.id not in existing_tax_ids:
                vat_sales_lines.append((0, 0, {
                    'declaration_id': self.id,
                    'tax_id': tax.id,
                    'description': tax.description,
                    'description_in_arabic':tax.description_in_arabic,
                    'amount': 0.0,
                    'taxamount': 0.0,
                }))

        if vat_sales_lines:
            self.with_context(skip_generate_lines=True).write({
                'vat_sales_outputs': vat_sales_lines,
            })

    @api.onchange('vat_registration_id', 'q_dates')
    def _onchange_dates(self):
        if self.vat_registration_id and self.q_dates:
            q1_date = self.vat_registration_id.vat_due_date_q1
            q2_date = self.vat_registration_id.vat_due_date_q2
            q3_date = self.vat_registration_id.vat_due_date_q3
            q4_date = self.vat_registration_id.vat_due_date_q4

            date_mapping = {
                'q1': q1_date,
                'q2': q2_date,
                'q3': q3_date,
                'q4': q4_date
            }

            if self.q_dates in date_mapping and date_mapping[self.q_dates]:
                self.date_from = date_mapping[self.q_dates]
                self.date_to = self.date_from + relativedelta(months=3) - relativedelta(days=1)
                self.due_date = self.date_to - timedelta(days=2)
            else:
                self.date_from = self.date_from or False
                self.date_to = self.date_to or False
                self.due_date = self.due_date or False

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
            'align': 'left',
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
        bold_title = workbook.add_format({'bold': True ,'bg_color': 'white'})

        for record in self:


            worksheet = workbook.add_worksheet("VAT Declaration 201")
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


            worksheet.merge_range('B1:C1', "VAT Declaration 201", title_format_centered)
            worksheet.merge_range('E1:F1', "إقرار ضريبة القيمة المضافة 201 ", title_format_centered)
            worksheet.write("C2", "Ref:", bold_title)
            worksheet.merge_range("D2:E2", record.name or "N/A" ,bold_title)
            worksheet.write("C3", "Date:", bold_title)
            worksheet.merge_range("D3:E3", record.date_from.strftime('%Y-%m-%d') if record.date_from else "N/A" ,date_format)
            worksheet.write("C4", "Tax Registration Number (TRN):", bold_title)
            worksheet.merge_range("D4:E4", record.trn or "N/A" ,bold_title)
            worksheet.write("C5", "Legal Name in English:", bold_title)
            worksheet.merge_range("D5:E5", record.legal_name or "N/A" ,bold_title)

            worksheet.merge_range("B7:C7", "Description", header_format2)
            worksheet.write("D7", "Amount (AED)", header_format)
            worksheet.write("E7", "VAT Amount (AED)", header_format)
            worksheet.write("F7", "Adjustment (AED)", header_format)

            row = 7
            start_data_row = row
            worksheet.merge_range(row, 1,row, 5, '  ضريبة القيمة المضافة على المبيعات وجميع المخرجات الأخرى Value Added Tax on sales and all other outputs ', currency_format1)
            row +=1
            for line in record.vat_sales_outputs:
                if line.line_type == 'sale':
                    worksheet.merge_range(row, 1,row, 2, f"{line.description}\n{line.description_in_arabic}", cell_format1)
                    worksheet.write(row, 3, line.amount, currency_format)
                    worksheet.write(row, 4, line.taxamount, currency_format)
                    worksheet.write(row, 5, line.adjustment, currency_format)
                    row += 1
            worksheet.merge_range(row, 1,row, 2, "Total Sale", header_format1)
            worksheet.write(row, 3, record.total_sales, bold_currency_format)
            worksheet.write(row, 4, record.total_sales_vat, bold_currency_format)
            row += 2
            worksheet.merge_range(row, 1, row, 2, "Description", header_format2)
            worksheet.write(row, 3, "Amount (AED)", header_format)
            worksheet.write(row, 4, "VAT Amount (AED)", header_format)
            worksheet.write(row, 5, "Adjustment (AED)", header_format)
            row += 1
            worksheet.merge_range(row, 1, row, 5, 'Value Added Tax on expenses and all other inputsضريبة القيمة المضافة على المصروفات وجميع المدخلات الأخرى    ',
                                  currency_format1)
            row += 1
            for line in record.vat_sales_outputs:
                if line.line_type == 'purchase':
                    worksheet.merge_range(row, 1, row, 2, f"{line.description}\n{line.description_in_arabic}", cell_format1)
                    worksheet.write(row, 3, line.amount, currency_format)
                    worksheet.write(row, 4, line.taxamount, currency_format)
                    worksheet.write(row, 5, line.adjustment, currency_format)
                    row += 1
            row += 1
            worksheet.merge_range(row, 1,row, 2, "Total Purchase", header_format1)
            worksheet.write(row, 3, record.total_purchase, bold_currency_format)
            worksheet.write(row, 4, record.total_purchase_vat, bold_currency_format)

            end_data_row = row

            # Add "Net VAT Due" section
            row += 3
            worksheet.merge_range(row, 1,row, 2, "Net VAT Due", header_format1)
            row += 1
            worksheet.write(row, 2, "Total Value of Due Tax for the Period", bold)
            worksheet.write(row, 4,  record.total_sales_vat, bold_currency_format)
            row += 1
            worksheet.write(row, 2, "Total Value of Recoverable Tax for the Period", bold)
            worksheet.write(row, 4,record.total_purchase_vat, bold_currency_format)
            row += 1
            worksheet.write(row, 2, "Payable Tax for the Period", bold)
            worksheet.write(row, 4, ( record.total_sales_vat - record.total_purchase_vat), bold_currency_format)

            # ========== Second Sheet ==========
            line_num = 1
            for lines in  record.vat_sales_outputs:
                if lines.taxamount:
                    sheet_name = (f"VAT Line - {line_num}")[:31]
                    sheet = workbook.add_worksheet(sheet_name)

                    # Set column widths (starting from B, so indexes are shifted)
                    sheet.set_column('B:B', 15)  # Date
                    sheet.set_column('C:C', 25)  # Move Line Name
                    sheet.set_column('D:D', 20)  # Entry Number
                    sheet.set_column('E:E', 25)  # Partner
                    sheet.set_column('F:F', 20)  # Journal
                    sheet.set_column('G:G', 25)  # Account
                    sheet.set_column('H:H', 20)  # Tax amount
                    sheet.set_column('I:I', 20)  # Total amount
                    sheet.set_column('J:J', 20)  # Total amount
                    row = 2
                    sheet.write(row  , 1, "Ref:", bold_title)
                    sheet.merge_range( row , 2, row , 5, record.name or "N/A", bold_title)
                    row += 1
                    sheet.write(row , 1, "Date:", bold_title)
                    sheet.merge_range(row , 2, row , 5, record.date_from.strftime('%Y-%m-%d') if record.date_from else "N/A",
                                          date_format)
                    row += 1
                    sheet.write(row,1, "Tax Registration Number (TRN):", bold_title)
                    sheet.merge_range(row, 2, row, 5, record.trn or "N/A", bold_title)
                    row += 1
                    sheet.write(row, 1, "Legal Name in English:", bold_title)
                    sheet.merge_range(row , 2, row , 5, record.legal_name or "N/A", bold_title)

                    row += 1
                    # Title Section
                    sheet.merge_range(row , 1 , row, 5, f"VAT {'Output' if lines.line_type == 'sale' else 'Input' if lines.line_type == 'purchase' else ''} Details", title_format)
                    row += 1
                    headers = ['Date', 'Tax Description', 'Entry Number', 'Partner', 'Journal', 'Account','Amount', 'Tax',
                               'Total']
                    for col, header in enumerate(headers, start=1):
                        sheet.write(row, col, header, header_format)

                    # Write data starting from col=1 (column B)
                    row += 1
                    for line in lines.move_line_ids:
                        sheet.write(row, 1, str(line.date) if line.date else '', cell_format)
                        sheet.write(row, 2, line.name or '', cell_format)
                        sheet.write(row, 3, line.move_name or '', cell_format)
                        sheet.write(row, 4, line.partner_id.name or '', cell_format)
                        sheet.write(row, 5, line.journal_id.name or '', cell_format)
                        sheet.write(row, 6, line.account_id.name or '', cell_format)
                        amount = line.debit if line.debit else line.credit
                        sheet.write(row, 7, line.tax_base_amount or 0.0, currency_format)
                        sheet.write(row, 8, line.debit if line.debit else line.credit, currency_format)
                        sheet.write(row, 9, (line.tax_base_amount or 0.0) + (amount or 0.0), currency_format)

                        row += 1
                    line_num +=1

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


class VatConfigration(models.Model):
    _name = 'vat.configration'
    _description = 'Vat Configration'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_name = 'name'

    company_id = fields.Many2one(
        comodel_name='res.company',
        string='company',
        required=False, change_default=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        related='company_id.currency_id',
        depends=['company_id.currency_id'],
        store=True, precompute=True)

    name = fields.Char(string='Configration line', compute='_compute_complete_name', store=True)
    active = fields.Boolean(string='Active', default=True)
    
    number = fields.Integer(
        string='Number', 
        required=False)

    vat_input_account_id = fields.Many2one(
        'account.account',
        string='VAT Input Account',
        required=True,
        default=lambda self: self._get_vat_account('VAT Input')
    )

    vat_output_account_id = fields.Many2one(
        'account.account',
        string='VAT Output Account',
        required=True,
        default=lambda self: self._get_vat_account('VAT Output')
    )

    def _get_vat_account(self, account_name):
        # Search for the account based on the name
        account = self.env['account.account'].search([('name', '=', account_name)], limit=1)
        return account.id if account else False

    @api.depends('vat_input_account_id.name', 'vat_output_account_id.name' ,'vat_input_account_id.code', 'vat_output_account_id.code')
    def _compute_complete_name(self):
        for confg in self:
            if confg.vat_input_account_id and confg.vat_output_account_id:
                confg.name = '%s / %s / %s / %s' % (
                    confg.vat_input_account_id.code or '',
                    confg.vat_input_account_id.name or '' ,
                    confg.vat_output_account_id.code or '',
                    confg.vat_output_account_id.name or '' ,

                )
            else:
                confg.name = 'New'



class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    tax_line_id = fields.Many2one(
        comodel_name="account.tax", string="Originator Tax", copy=False, index=True ,readonly=False
    )
