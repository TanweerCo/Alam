# Copyright (C) Softhealer Technologies.

from odoo import api, fields, models , _
import qrcode
import base64
from io import BytesIO
from num2words import num2words
from odoo.exceptions import ValidationError, UserError
from odoo.tools import (
    date_utils,
    email_re,
    email_split,
    float_compare,
    float_is_zero,
    float_repr,
    format_amount,
    format_date,
    formatLang,
    frozendict,
    get_lang,
    groupby,
    is_html_empty,
    sql
)

class AccountInvoiceLine(models.Model):
    _inherit = "account.move.line"

    pdc_id = fields.Many2one('pdc.wizard')


class AccountInvoice(models.Model):
    _inherit = "account.move"

    is_boolean = fields.Boolean(compute="compute_is_boolean")
    pdc_id = fields.Many2one('pdc.wizard')
    pdc_payment_ids = fields.Many2many('pdc.wizard', compute='_compute_pdc_payment_invoice', string='PDC Payments')
    pdc_payment_count = fields.Integer("PDC Payments", compute='_compute_pdc_payment')
    total_pdc_payment = fields.Monetary("Total PDC", compute='_compute_total_pdc')
    total_pdc_pending = fields.Monetary("Pending PDC", compute='_compute_total_pdc')
    total_pdc_cancel = fields.Monetary("Cancelled/Returned PDC", compute='_compute_total_pdc')
    total_pdc_received = fields.Monetary("Cleared PDC", compute='_compute_total_pdc')
    state = fields.Selection(selection_add=[
        ('replaced', 'Replaced'),
    ], ondelete={'replaced': 'set default'})

    def compute_is_boolean(self):
        for rec in self:
            rec.is_boolean = False
            if rec.pdc_payment_ids.filtered(lambda x: x.state in ['registered', 'deposited']):
                rec.is_boolean = True

    def open_pdc_payment(self):
        action = self.env.ref('tanweer_pdc.action_pdc_payments').read()[0]
        action['domain'] = [('id', 'in', self.pdc_payment_ids.ids)]
        return action

    def _compute_pdc_payment(self):
        for rec in self:
            rec.pdc_payment_count = len(rec.pdc_payment_ids)

    @api.depends('pdc_payment_ids.state', 'pdc_payment_ids.payment_amount')
    def _compute_total_pdc(self):
        for rec in self:
            rec.total_pdc_payment = 0.0
            rec.total_pdc_pending = 0.0
            rec.total_pdc_cancel = 0.0
            rec.total_pdc_received = 0.0
            for pdc_payment in rec.pdc_payment_ids:
                if pdc_payment.state == 'pass':
                    rec.total_pdc_received += pdc_payment.payment_amount
                elif pdc_payment.state in ('cancel', 'returned', 'hold', 'reverse'):
                    rec.total_pdc_cancel += pdc_payment.payment_amount
                else:
                    rec.total_pdc_pending += pdc_payment.payment_amount
            rec.total_pdc_payment = rec.total_pdc_pending + rec.total_pdc_received + rec.total_pdc_cancel

    def _compute_pdc_payment_invoice(self):
        Pdc = self.env['pdc.wizard']
        for move in self:
            pdcs = Pdc.search(['|', '|',
                ('invoice_id', '=', move.id),
                ('invoice_ids', 'in', move.id),
                ('line_invoice_partial.invoice_id', '=', move.id),
            ])
            move.pdc_payment_ids = [(6, 0, pdcs.ids)]

    def action_create_pdc_wizard(self):
        self.ensure_one()
        form_view = self.env.ref('tanweer_pdc.tanweer_pdc_payment_form_view').id
        if self.move_type == 'in_invoice':
            payment_type = 'send_money'
        else:
            payment_type = 'receive_money'

        context = {
            'default_payment_type': payment_type,
            'default_partner_id': self.partner_id.id,
            'default_payment_amount': self.amount_residual,
            'default_currency_id': self.currency_id.id,
            'default_amount': self.amount_residual,
            'default_payment_date': fields.Date.today(),
            'default_due_date': fields.Date.today(),
            'default_memo': 'Payment for ' + self.name,
            'default_state': 'draft',
            'default_invoice_id': self.id,
            'default_line_invoice_partial': [(0, 0, {'invoice_id': self.id, 'partial_amount': self.amount_residual})],
        }
        return {
            'name': 'PDC Wizard',
            'view_mode': 'form',
            'res_model': 'pdc.wizard',
            'view_id': form_view,
            'target': 'new',
            'type': 'ir.actions.act_window',
            'context': context,
        }

    def _compute_payments_widget_to_reconcile_info(self):
        for move in self:
            move.invoice_outstanding_credits_debits_widget = False
            move.invoice_has_outstanding = False

            if move.state != 'posted' \
                    or move.payment_state not in ('not_paid', 'partial') \
                    or not move.is_invoice(include_receipts=True):
                continue

            pay_term_lines = move.line_ids \
                .filtered(lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable'))

            domain = [
                ('account_id', 'in', pay_term_lines.account_id.ids),
                ('parent_state', '=', 'posted'),
                ('partner_id', '=', move.commercial_partner_id.id),
                ('reconciled', '=', False),
                '|', ('amount_residual', '!=', 0.0), ('amount_residual_currency', '!=', 0.0),
            ]

            payments_widget_vals = {'outstanding': True, 'content': [], 'move_id': move.id}

            if move.is_inbound():
                domain.append(('balance', '<', 0.0))
                payments_widget_vals['title'] = _('Outstanding credits')
            else:
                domain.append(('balance', '>', 0.0))
                payments_widget_vals['title'] = _('Outstanding debits')

            for line in self.env['account.move.line'].search(domain):

                if line.currency_id == move.currency_id:
                    # Same foreign currency.
                    amount = abs(line.amount_residual_currency)
                else:
                    # Different foreign currencies.
                    amount = line.company_currency_id._convert(
                        abs(line.amount_residual),
                        move.currency_id,
                        move.company_id,
                        line.date,
                    )

                if move.currency_id.is_zero(amount):
                    continue

                payments_widget_vals['content'].append({
                    'journal_name': line.ref or line.move_id.name,
                    'amount': amount,
                    'currency_id': move.currency_id.id,
                    'id': line.id,
                    'move_id': line.move_id.id,
                    'date': fields.Date.to_string(line.date),
                    'account_payment_id': line.payment_id.id,
                    'bank_reference': line.payment_id.bank_reference,
                    'pdc_date': line.payment_id.date,
                })

            if not payments_widget_vals['content']:
                continue

            move.invoice_outstanding_credits_debits_widget = payments_widget_vals
            move.invoice_has_outstanding = True

    @api.depends('move_type', 'line_ids.amount_residual')
    def _compute_payments_widget_reconciled_info(self):
        for move in self:
            payments_widget_vals = {'title': _('Less Payment'), 'outstanding': False, 'content': []}

            if move.state == 'posted' and move.is_invoice(include_receipts=True):
                reconciled_vals = []
                reconciled_partials = move._get_all_reconciled_invoice_partials()
                for reconciled_partial in reconciled_partials:
                    counterpart_line = reconciled_partial['aml']
                    if counterpart_line.move_id.ref:
                        reconciliation_ref = '%s (%s)' % (counterpart_line.move_id.name, counterpart_line.move_id.ref)
                    else:
                        reconciliation_ref = counterpart_line.move_id.name
                    if counterpart_line.amount_currency and counterpart_line.currency_id != counterpart_line.company_id.currency_id:
                        foreign_currency = counterpart_line.currency_id
                    else:
                        foreign_currency = False

                    reconciled_vals.append({
                        'name': counterpart_line.name,
                        'journal_name': counterpart_line.journal_id.name,
                        'amount': reconciled_partial['amount'],
                        'currency_id': move.company_id.currency_id.id if reconciled_partial['is_exchange'] else
                        reconciled_partial['currency'].id,
                        'date': counterpart_line.date,
                        'partial_id': reconciled_partial['partial_id'],
                        'account_payment_id': counterpart_line.payment_id.id,
                        'payment_method_name': counterpart_line.payment_id.payment_method_line_id.name,
                        'move_id': counterpart_line.move_id.id,
                        'bank_reference': counterpart_line.payment_id.bank_reference,
                        'ref': reconciliation_ref,
                        # these are necessary for the views to change depending on the values
                        'is_exchange': reconciled_partial['is_exchange'],
                        'amount_company_currency': formatLang(self.env, abs(counterpart_line.balance),
                                                              currency_obj=counterpart_line.company_id.currency_id),
                        'amount_foreign_currency': foreign_currency and formatLang(self.env,
                                                                                   abs(counterpart_line.amount_currency),
                                                                                   currency_obj=foreign_currency)
                    })
                payments_widget_vals['content'] = reconciled_vals

            if payments_widget_vals['content']:
                move.invoice_payments_widget = payments_widget_vals
            else:
                move.invoice_payments_widget = False

    def action_open_edit_status_doc(self):
        self.ensure_one()
        if self.payment_id:
            name = _("Payment")
            res_model = 'account.payment'
            res_id = self.payment_id.id

        elif self.statement_line_id:
            name = _("Bank Transaction")
            res_model = 'account.bank.statement.line'
            res_id = self.statement_line_id.id
        else:
            name = _("Journal Entry")
            res_model = 'account.move'
            res_id = self.id
        self.payment_id.action_cancel()
        return {
            'name': name,
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'res_model': res_model,
            'res_id': res_id,
            'target': 'current',
        }

    def action_open_edit_status2_doc(self):
        self.ensure_one()
        if self.payment_id:
            name = _("Payment")
            res_model = 'account.payment'
            res_id = self.payment_id.id

        elif self.statement_line_id:
            name = _("Bank Transaction")
            res_model = 'account.bank.statement.line'
            res_id = self.statement_line_id.id
        else:
            name = _("Journal Entry")
            res_model = 'account.move'
            res_id = self.id
        self.payment_id.action_post()
        return {
            'name': name,
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'res_model': res_model,
            'res_id': res_id,
            'target': 'current',
        }


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    line_invoice_partial = fields.One2many(
        comodel_name='payment.to.reconcile',
        inverse_name='pdc_reconcile_partial',
        string=' partial payment',
        required=False)
    deposit_state = fields.Selection([
           ('deposit', 'Deposit'),
           ('pending', 'Pending')
      ], string=' Deposit State', default='pending')
    total_partial = fields.Float(
        string='Total Partial',
        required=False)
    total_amount_invoice_amount = fields.Float(string="Amount Residual Invoice" , store=True)
    to_bank_journal_id = fields.Many2one(
        'account.journal',
        string="Bank Account Transfer ",
        domain=[('type', '=', 'bank')],
    )
    transfer_journal = fields.Many2one(
        'account.move',
        string="journal Transfer ",
        readonly=True,
        ondelete='set null',
    )
    payment_Cheque_Guarantee = fields.Boolean(string=' Is Payment Cheque Guarantee')
    amount_in_word = fields.Char(string="Amount In Word", store=True, compute="_compute_amount_in_words")
    misc_journal_id = fields.Many2one(
        'account.journal',
        string='Miscellaneous Journal',
        domain=[('type', '=', 'general')],
        default=lambda self: self._default_misc_journal()

    )

    # default=lambda self: self.env.ref('tanweer_pdc.account_journal_misc')
    @api.model
    def _default_misc_journal(self):
        return self.env['account.journal'].search([('code', '=', 'MI-DTB')], limit=1).id

    def action_view_journal_transfer(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.misc_journal_id.id,
            'target': 'current',
        }

    def action_deposit_to_bank(self):
        for record in self :
            if not record.to_bank_journal_id:
                raise UserError("Please select Bank Account to Deposit.")
            if record.journal_id.type != 'cash':
                raise UserError("This deposit action is only allowed for cash payments.")
            if record.state != 'posted':
                raise UserError("Only Posted Cash Payments Can Deposit")


            move = self.env['account.move'].create({
                'journal_id': record.misc_journal_id.id,
                'move_type': 'entry',  # For Miscellaneous
                'ref' : f"Transfer Cash - {record.ref}",
                'line_ids': [
                    (0, 0, {
                        'account_id': record.journal_id.default_account_id.id,
                        'name': f"Transfer Cash - {record.ref}",
                        'credit': record.amount,
                    }),
                    (0, 0, {
                        'account_id': record.to_bank_journal_id.default_account_id.id,
                        'name': f"Transfer Cash - {record.ref}",
                        'debit': record.amount,

                    }),
                ]
            })
            move.action_post()
            record.transfer_journal = move
            record.deposit_state = 'deposit'

    def action_draft(self):
        res = super(AccountPayment, self).action_draft()
        for record in self:
            if record.transfer_journal:
                if record.transfer_journal.state == 'posted':
                    record.transfer_journal.button_draft()
                record.transfer_journal.unlink()
            record.transfer_journal = False
            record.deposit_state = 'pending'
        return res

    @api.depends('currency_id','amount')
    def _compute_amount_in_words(self):
        for pay in self:
            if pay.currency_id:
                pay.amount_in_word = pay.currency_id.amount_to_text(pay.amount)
            else:
                pay.amount_in_word = False

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        self.line_invoice_partial.unlink()
        for record in self:
            if record.partner_id:
                # Search for all invoices related to the selected partner
                invoices = self.env['account.move'].search([
                    ('partner_id', '=', record.partner_id.id),
                    ('move_type', '=', 'out_invoice'),  # Only fetch customer invoices
                    ('payment_state', '!=', 'paid')  # Exclude paid invoices
                ])
                balance = 0.0
                for invoicew in invoices:
                    balance += invoicew.amount_total
                # Prepare data for the One2many field
                invoice_lines = [(0, 0, {'invoice_id': invoice.id}) for invoice in invoices]
                # Assign the invoices to the One2many field
                record.line_invoice_partial = invoice_lines
                record.total_amount_invoice_amount = balance

    @api.onchange('amount')
    def _onchange_amount_partial_id(self):
        for record in self:
            amount_percinteg = []
            part_p = []

            if record.line_invoice_partial and record.amount:

                for rec in record.line_invoice_partial:
                    if record.total_amount_invoice_amount > 0:
                        # Calculate the percentage
                        part_p = (rec.amount_total / record.total_amount_invoice_amount) * 100
                        # Calculate the partial amount
                        amount = (record.amount * part_p) / 100
                        # Limit partial amount to the residual amount
                        partial_amount = min(amount, rec.amount_residual)
                        # Update data for the One2many record

                        amount_percinteg.append((1, rec.id, {
                            'partial_amount': partial_amount,
                            'partial_p': part_p
                        }))
                # Update the One2many field in-memory
                if amount_percinteg:
                    record.update({'line_invoice_partial': amount_percinteg})

    def action_onchange_partner_id(self):
        self.line_invoice_partial.unlink()
        for record in self:
            if record.partner_id:
                # Search for all invoices related to the selected partner
                invoices = self.env['account.move'].search([
                    ('partner_id', '=', record.partner_id.id),
                    ('move_type', '=', 'out_invoice'),  # Only fetch customer invoices
                    ('payment_state', '!=', 'paid')  # Exclude paid invoices
                ])
                balance = 0.0
                for invoicew in invoices:
                    balance += invoicew.amount_total
                # Prepare data for the One2many field
                invoice_lines = [(0, 0, {'invoice_id': invoice.id}) for invoice in invoices]
                # Assign the invoices to the One2many field
                record.line_invoice_partial = invoice_lines
                record.total_amount_invoice_amount = balance


    def action_onchange_partner_partial_payment(self):
        for record in self:
            amount_percinteg = []
            part_p = []
            if record.line_invoice_partial:

                for rec in record.line_invoice_partial:
                    if record.total_amount_invoice_amount > 0:
                        # Calculate the percentage
                        part_p = (rec.amount_total / record.total_amount_invoice_amount) * 100
                        # Calculate the partial amount
                        amount = (record.amount * part_p) / 100
                        # Limit partial amount to the residual amount
                        partial_amount = min(amount, rec.amount_residual)
                        # Update data for the One2many record
                        if rec.id:
                            amount_percinteg.append((1, rec.id, {
                                'partial_amount': partial_amount ,
                                'partial_p': part_p
                            }))
                # Update the One2many field in-memory
                if amount_percinteg:
                    record.update({'line_invoice_partial': amount_percinteg})


    def action_partial_reconcile_custom(self):
        for record in self :
            for line in  record.line_invoice_partial:
                move_line_id = self.env['account.move.line'].browse(record.line_ids[1].id)
                move = self.env['account.move'].browse(line.invoice_id.id)
                invoice_move = move.line_ids.filtered(lambda r: not r.reconciled and r.account_id.account_type in ('liability_payable', 'asset_receivable'))
                payment_move = move_line_id
                amount_in_currency = line.partial_amount

                if move.currency_id != move_line_id.company_currency_id:
                    amount_in_currency = amount = move.currency_id._convert(
                        abs(line.partial_amount),
                        move_line_id.company_currency_id,
                        move.company_id,
                        move.invoice_date,
                    )
                if move.move_type in ('out_invoice', 'out_refund'):
                    if move.move_type == 'out_invoice':
                        self.env['account.partial.reconcile'].create({
                            'amount': abs(line.partial_amount),
                            'debit_amount_currency': abs(line.partial_amount),
                            'credit_amount_currency': abs(line.partial_amount),
                            'debit_move_id': invoice_move.id,
                            'credit_move_id': payment_move.id
                        })
                    else:
                        self.env['account.partial.reconcile'].create({
                            'amount': abs(line.partial_amount),
                            'debit_amount_currency': abs(line.partial_amount),
                            'credit_amount_currency': abs(line.partial_amount),
                            'credit_move_id': invoice_move.id,
                            'debit_move_id': payment_move.id
                        })
                else:
                    if move.move_type == 'in_invoice':
                        self.env['account.partial.reconcile'].create({
                            'amount': abs(line.partial_amount),
                            'debit_amount_currency': abs(line.partial_amount),
                            'credit_amount_currency': abs(line.partial_amount),
                            'debit_move_id': payment_move.id,
                            'credit_move_id': invoice_move.id,
                        })
                    else:
                        self.env['account.partial.reconcile'].create({
                            'amount': abs(line.partial_amount),
                            'debit_amount_currency': abs(line.partial_amount),
                            'credit_amount_currency': abs(line.partial_amount),
                            'credit_move_id': payment_move.id,
                            'debit_move_id': invoice_move.id,
                        })
            self.action_post()
            if self.journal_id.type != 'cash':
                self.deposit_state = 'deposit'

        return {'type': 'ir.actions.client', 'tag': 'reload'}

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
                qr.add_data("Employee : ")
                qr.add_data(rec.partner_id.name)
                qr.add_data("Phone : ")
                qr.add_data(rec.partner_id.phone)
                qr.make(fit=True)
                img = qr.make_image()
                temp = BytesIO()
                img.save(temp, format="PNG")
                qr_image = base64.b64encode(temp.getvalue())
                rec.update({'qr_code': qr_image})\






class PaymentToReconcile(models.Model):
    _name = 'payment.to.reconcile'
    _description = 'Invoice To Reconcile'

    pdc_reconcile_partial = fields.Many2one(
        comodel_name='account.payment',
        string='Pdc_reconcile_partial',
        required=False)

    invoice_date_due = fields.Date(
        string='Invoice Date Due', related="invoice_id.invoice_date_due",
        required=False)

    partner_id = fields.Many2one('res.partner', string="Customer/Vendor", tracking=True , related="pdc_reconcile_partial.partner_id")

    invoice_id = fields.Many2one(
        comodel_name='account.move',
        string='Invoice_id',
        required=False)

    # student_id = fields.Many2one('student.student', string='Student', related='invoice_id.student_id')

    currency_id = fields.Many2one('res.currency', string='Currency' , related="invoice_id.currency_id")

    amount_paid = fields.Monetary(
        string='Amount Paid',currency_field='currency_id', related="invoice_id.amount_paid",
        required=False)

    amount_total = fields.Monetary(
        string='Amount Total',currency_field='currency_id', related="invoice_id.amount_total",
        required=False)

    payment_stats = fields.Selection(
        string='Payment Stats',
        selection=[('not_paid', 'Not Paid'),('paid', 'Paid'),('partial', 'Partial'),('reversed', 'Reversed'),('invoicing_legacy', 'Invoicing App Legacy'),
                   ('in_payment', 'In Payment'), ], related="invoice_id.payment_state",
        required=False)

    amount_residual = fields.Monetary(
        string='Amount Due', currency_field='currency_id', related="invoice_id.amount_residual",
        required=False)

    partial_amount = fields.Float(
        string='Partial Amount',
        required=False)



    partial_p = fields.Float(
        string='%',
        required=False)



