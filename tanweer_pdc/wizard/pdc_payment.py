# Copyright (C) Softhealer Technologies.

from datetime import timedelta, date
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from num2words import num2words
import logging
from datetime import date,datetime

_logger = logging.getLogger(__name__)

class Attachment(models.Model):
    _inherit = 'ir.attachment'

    pdc_id = fields.Many2one('pdc.wizard')


class PDC_wizard(models.Model):
    _name = "pdc.wizard"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = "PDC Wizard"

    name = fields.Char("Name", tracking=True)
    payment_type = fields.Selection([
        ('receive_money', 'Receive Money'),
        ('send_money', 'Send Money')
    ], string="Payment Type", default='receive_money', tracking=True )
    payment_Cheque_Guarantee = fields.Boolean(string=' Is Payment Cheque Guarantee')
    # bank_Cheque = fields.Many2one(
    #     comodel_name='res.bank',
    #     string='Cheque Bank',
    #     required=False)



    payment_method_line_id = fields.Many2one('account.payment.method.line', string='Payment Method',
                                             readonly=False, store=True,
                                             compute='_compute_payment_method_line_id',
                                             domain="[('id', 'in', available_payment_method_line_ids)]",
                                             help="Manual: Pay or Get paid by any method outside of Odoo.\n"
                                                  "Payment Providers: Each payment provider has its own Payment Method. Request a transaction on/to a card thanks to a payment token saved by the partner when buying or subscribing online.\n"
                                                  "Check: Pay bills by check and print it from Odoo.\n"
                                                  "Batch Deposit: Collect several customer checks at once generating and submitting a batch deposit to your bank. Module account_batch_payment is necessary.\n"
                                                  "SEPA Credit Transfer: Pay in the SEPA zone by submitting a SEPA Credit Transfer file to your bank. Module account_sepa is necessary.\n"
                                                  "SEPA Direct Debit: Get paid in the SEPA zone thanks to a mandate your partner will have granted to you. Module account_sepa is necessary.\n")
    available_payment_method_line_ids = fields.Many2many('account.payment.method.line',
                                                         compute='_compute_payment_method_line_fields')

    line_invoice_partial = fields.One2many(
        comodel_name='invoice.to.reconcile',
        inverse_name='pdc_reconcile_partial',
        string='partial payment',
        required=False)
    partner_id = fields.Many2one('res.partner', string="Customer/Vendor", tracking=True)
    payment_amount = fields.Monetary("Payment Amount", tracking=True)
    currency_id = fields.Many2one('res.currency', string="Currency",
                                  default=lambda self: self.env.company.currency_id,
                                  tracking=True, required=True)
    reference = fields.Char("Cheque Reference", tracking=True)
    journal_id = fields.Many2one(
        'account.journal',
        string="Payment Journal",
        domain=[('type', '=', 'bank')],
        tracking=True,
        required=True,
    )
    copied_pdc_id = fields.Many2one('pdc.wizard', string='old PDC', readonly=True)
    pdc_customer_pass = fields.Many2one(
        'account.account', string="PDC Account for customer Pass ", related="journal_id.default_account_id")
    pdc_vendor_pass = fields.Many2one(
        'account.account', string="PDC Account for Vendor Pass " , related="journal_id.default_account_id")

    payment_date = fields.Date("Payment Date", default=fields.Date.today(), required=True, tracking=True)
    due_date = fields.Date("Cheque Date", tracking=True, required=True)
    memo = fields.Char("Memo", tracking=True)
    agent = fields.Char("Agent", tracking=True)
    bank_id = fields.Many2one('res.bank', string="Cheque Bank", tracking=True)
    attachment_ids = fields.Many2many('ir.attachment', string='Cheque Image')
    company_id = fields.Many2one('res.company', string='Company',
                                 default=lambda self: self.env.company, tracking=True)
    invoice_id = fields.Many2one('account.move', string="Invoice/Bill", tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('registered', 'Registered'),
        ('pass', 'Clearance'),
        ('returned', 'Returned'),
        ('hold', 'Hold'),
        ('reverse', 'Replace'),
        ('cancel', 'Cancel'),
    ], string="State", default='draft', tracking=True)
    deposited_debit = fields.Many2one('account.move.line')
    deposited_credit = fields.Many2one('account.move.line')
    invoice_ids = fields.Many2many('account.move')
    account_move_ids = fields.Many2many('account.move', compute="compute_account_moves")
    done_date = fields.Date(string="Done Date", tracking=True)
    deposit_move_id = fields.Many2one("account.move", copy=False)
    endorsement_cheque = fields.Boolean(string="Endorsement Cheque")
    endorse_partner_id = fields.Many2one("res.partner", string="Endorse to Partner")
    check_cleared = fields.Boolean(string='Check Cleared')
    replacement_move_id = fields.Many2one('account.move', string='Replacement Journal Entry')
    replacement_type = fields.Selection([
        ('cash', 'Cash'),
        ('transfer', 'Bank Transfer'),
        ('new_check', 'New Check'),
    ], string='Replacement Type')

    total_amount_residual = fields.Float(string="Total Amount Residual line", compute="_compute_total_amount_residual",
                                         store=True)

    total_amount_invoice_amount = fields.Float(string="Amount Residual Invoice", store=True)

    def unlink(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("You can only delete draft state PDC"))
        return super().unlink()

    @api.constrains('payment_date', 'due_date')
    def _check_due_date(self):
        for record in self:
            if record.due_date and record.payment_date:
                if record.due_date < record.payment_date:
                    raise ValidationError("Cheque Date (Due Date) cannot be earlier than Payment Date.")

    def action_open_replace_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Replace PDC',
            'res_model': 'pdc.replace.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_pdc_id': self.id,
            }
        }

    def action_onchange_partner_partial_id(self):
        for record in self:
            amount_percinteg = []
            part_p = []
            if record.line_invoice_partial:
                for rec in record.line_invoice_partial:
                    if record.total_amount_invoice_amount > 0:
                        # Calculate the percentage
                        part_p = (rec.amount_total / record.total_amount_invoice_amount) * 100
                        # Calculate the partial amount
                        amount = (record.payment_amount * part_p) / 100
                        # Limit partial amount to the residual amount
                        partial_amount = min(amount, rec.amount_residual)
                        # Update data for the One2many record
                        if rec.id:
                            amount_percinteg.append((1, rec.id, {
                                'partial_amount': partial_amount,
                                'partial_p': part_p
                            }))
                # Update the One2many field in-memory
                if amount_percinteg:
                    record.update({'line_invoice_partial': amount_percinteg})

    @api.onchange('line_invoice_partial')
    def _onchange_partner_partial_id(self):
        for record in self:
            amount_percinteg = []
            part_p = []
            if record.line_invoice_partial:
                for rec in record.line_invoice_partial:
                    if record.total_amount_invoice_amount > 0:
                        # Calculate the percentage
                        part_p = (rec.amount_total / record.total_amount_invoice_amount) * 100
                        # Calculate the partial amount
                        amount = (record.payment_amount * part_p) / 100
                        # Limit partial amount to the residual amount
                        partial_amount = min(amount, rec.amount_residual)
                        # Update data for the One2many record
                        if rec.id:
                            amount_percinteg.append((1, rec.id, {
                                'partial_amount': partial_amount,
                                'partial_p': part_p
                            }))
                # Update the One2many field in-memory
                if amount_percinteg:
                    record.update({'line_invoice_partial': amount_percinteg})

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        self.line_invoice_partial.unlink()
        for record in self:
            if record.partner_id and record.payment_type=='receive_money':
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
            else:
                invoices = self.env['account.move'].search([
                    ('partner_id', '=', record.partner_id.id),
                    ('move_type', '=', 'in_invoice'),  # Only fetch vendor invoices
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

    def action_onchange_partner_id(self):
        self.line_invoice_partial.unlink()
        for record in self:
            if record.partner_id and record.payment_type == 'receive_money':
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
            else:
                invoices = self.env['account.move'].search([
                    ('partner_id', '=', record.partner_id.id),
                    ('move_type', '=', 'in_invoice'),  # Only fetch vendor invoices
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

    @api.onchange('payment_amount')
    def _onchange_amount_id(self):
        for record in self:
            if record.payment_amount and record.payment_type == 'receive_money':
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
                record.total_amount_invoice_amount = balance
            else:
                invoices = self.env['account.move'].search([
                    ('partner_id', '=', record.partner_id.id),
                    ('move_type', '=', 'in_invoice'),  # Only fetch vendor invoices
                    ('payment_state', '!=', 'paid')  # Exclude paid invoices
                ])
                balance = 0.0
                for invoicew in invoices:
                    balance += invoicew.amount_total
                # Prepare data for the One2many field
                record.total_amount_invoice_amount = balance

    @api.onchange('payment_amount' , 'line_invoice_partial')
    def _onchange_amount_partial_id(self):
        for record in self:
            amount_percinteg = []
            part_p = []

            if record.line_invoice_partial and record.payment_amount:

                for rec in record.line_invoice_partial:
                    if record.total_amount_invoice_amount > 0:
                        # Calculate the percentage
                        part_p = (rec.amount_total / record.total_amount_invoice_amount) * 100
                        # Calculate the partial amount
                        amount = (record.payment_amount * part_p) / 100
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

    @api.depends('line_invoice_partial.partial_amount')
    def _compute_total_amount_residual(self):
        for record in self:
            total = 0.0
            for res in record.line_invoice_partial:
                total += res.partial_amount
            record.total_amount_residual = total



    def action_partial_reconcile(self):
        for record in self:
            if record.line_invoice_partial:
                for line in record.line_invoice_partial:
                    move_line_id = self.env['account.move.line'].browse(record.deposited_credit.id)
                    move = self.env['account.move'].browse(line.invoice_id.id)
                    invoice_move = move.line_ids.filtered(lambda r: not r.reconciled and r.account_id.account_type in (
                        'liability_payable', 'asset_receivable'))
                    payment_move = move_line_id
                    amount_in_currency = line.partial_amount

                    if move.currency_id != move_line_id.company_currency_id:
                        amount_in_currency = move.currency_id._convert(
                            abs(line.partial_amount),
                            move_line_id.company_currency_id,
                            move.company_id,
                            move.invoice_date,
                        )

                    # 🚨 Skip if already reconciled
                    if not invoice_move or payment_move.reconciled:
                        continue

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
                    self.done_date = ''

            else:
                for line in record.invoice_id:
                    move_line_id = self.env['account.move.line'].browse(record.invoice_id.line_ids[1].id)
                    move = self.env['account.move'].browse(line.id)
                    invoice_move = move.line_ids.filtered(lambda r: not r.reconciled and r.account_id.account_type in (
                        'liability_payable', 'asset_receivable'))
                    payment_move = move_line_id
                    amount_in_currency = self.payment_amount

                    if move.currency_id != move_line_id.company_currency_id:
                        amount_in_currency = move.currency_id._convert(
                            abs(self.payment_amount),
                            move_line_id.company_currency_id,
                            move.company_id,
                            move.invoice_date,
                        )

                    # 🚨 Skip if already reconciled
                    if not invoice_move or payment_move.reconciled:
                        continue

                    if move.move_type in ('out_invoice', 'out_refund'):
                        if move.move_type == 'out_invoice':
                            self.env['account.partial.reconcile'].create({
                                'amount': abs(self.payment_amount),
                                'debit_amount_currency': abs(self.payment_amount),
                                'credit_amount_currency': abs(self.payment_amount),
                                'debit_move_id': invoice_move.id,
                                'credit_move_id': payment_move.id
                            })
                        else:
                            self.env['account.partial.reconcile'].create({
                                'amount': abs(self.payment_amount),
                                'debit_amount_currency': abs(self.payment_amount),
                                'credit_amount_currency': abs(self.payment_amount),
                                'credit_move_id': invoice_move.id,
                                'debit_move_id': payment_move.id
                            })
                    else:
                        if move.move_type == 'in_invoice':
                            self.env['account.partial.reconcile'].create({
                                'amount': abs(self.payment_amount),
                                'debit_amount_currency': abs(self.payment_amount),
                                'credit_amount_currency': abs(self.payment_amount),
                                'debit_move_id': payment_move.id,
                                'credit_move_id': invoice_move.id,
                            })
                        else:
                            self.env['account.partial.reconcile'].create({
                                'amount': abs(self.payment_amount),
                                'debit_amount_currency': abs(self.payment_amount),
                                'credit_amount_currency': abs(self.payment_amount),
                                'credit_move_id': payment_move.id,
                                'debit_move_id': invoice_move.id,
                            })
                    self.done_date = ''

        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def open_journal_entry(self):
        """
        Opens a list of journal entries filtered by pdc_id.
        """
        # Ensure pdc_id is selected before proceeding
        if not self.id:
            raise UserError("Please select a PDC Wizard to view related journal entries.")

        return {
            'type': 'ir.actions.act_window',
            'name': 'Journal Entries',
            'res_model': 'account.move',
            'view_mode': 'tree,form',
            'target': 'current',  # Open in the current window; use 'new' for a popup
            'domain': [('line_ids.pdc_id', '=', self.id)],  # Filter based on pdc_id in account.move.line
            'context': {
                'default_pdc_id': self.id,  # Pass pdc_id as default for new records
            },
        }

    def open_journal_items(self):
        """
        Opens a list of journal items filtered by pdc_id.
        """
        # Ensure pdc_id is selected before proceeding
        if not self.id:
            raise UserError("Please select a PDC Wizard to view related journal items.")

        return {
            'type': 'ir.actions.act_window',
            'name': 'Journal Items',
            'res_model': 'account.move.line',
            'view_mode': 'tree,form',
            'target': 'current',  # Open in the same window; change to 'new' for popup
            'domain': [('pdc_id', '=', self.id)],  # Filter journal items by pdc_id
            'context': {
                'default_pdc_id': self.id,  # Pass pdc_id as default for new records
            },
        }

    def open_attachments(self):
        """
        Opens a list of attachment filtered by pdc_id.
        """
        # Ensure pdc_id is selected before proceeding
        if not self.id:
            raise UserError("Please select a PDC Wizard to view related attachment.")

        return {
            'type': 'ir.actions.act_window',
            'name': 'Attachment',
            'res_model': 'ir.attachment',
            'view_mode': 'tree,form',
            'target': 'current',  # Open in the same window; change to 'new' for popup
            'domain': [('pdc_id', '=', self.id)],  # Filter attachment by pdc_id
            'context': {
                'default_pdc_id': self.id,  # Pass pdc_id as default for new records
            },
        }

    @api.model
    def create(self, vals):
        # Get payment_type from context first, then from vals
        payment_type = self._context.get('default_payment_type') or vals.get('payment_type')

        # Assign sequence based on payment_type
        if payment_type == 'receive_money':
            vals['name'] = self.env['ir.sequence'].next_by_code('pdc.payment.customer') or _('New')
        elif payment_type == 'send_money':
            vals['name'] = self.env['ir.sequence'].next_by_code('pdc.payment.vendor') or _('New')
        else:
            vals['name'] = _('New')  # Fallback

        # Optional validation
        if not vals.get('partner_id') or not vals.get('payment_amount'):
            raise ValidationError('Partner and Payment Amount are required.')

        return super(PDC_wizard, self).create(vals)

    @api.constrains("endorse_partner_id", "partner_id")
    def check_endorse_partner(self):
        for pdc_wizard in self.filtered(lambda pdc: pdc.endorse_partner_id):
            if pdc_wizard.endorse_partner_id == pdc_wizard.partner_id:
                raise ValidationError(_("Endorse to partner must not be the same partner"))

    @api.depends('payment_type', 'journal_id', 'currency_id')
    def _compute_payment_method_line_fields(self):
        for wizard in self:
            if wizard.journal_id:
                wizard.available_payment_method_line_ids = wizard.journal_id._get_available_payment_method_lines(
                    wizard.payment_type)
            else:
                wizard.available_payment_method_line_ids = False

    @api.depends('payment_type', 'journal_id')
    def _compute_payment_method_line_id(self):
        for wizard in self:
            if wizard.journal_id:
                available_payment_method_lines = wizard.journal_id._get_available_payment_method_lines(
                    wizard.payment_type)
            else:
                available_payment_method_lines = False

            # Select the first available one by default.
            if available_payment_method_lines:
                wizard.payment_method_line_id = available_payment_method_lines[0]._origin
            else:
                wizard.payment_method_line_id = False

    @api.depends('payment_type', 'partner_id')
    def compute_account_moves(self):
        for record in self:
            record.account_move_ids = False
            domain = [
                ('partner_id', '=', record.partner_id.id),
                ('payment_state', '!=', 'paid'),
                ('amount_residual', '!=', 0.0),
                ('state', '=', 'posted')
            ]

            if record.payment_type == 'receive_money':
                domain.extend([('move_type', '=', 'out_invoice')])
            else:
                domain.extend([('move_type', '=', 'in_invoice')])

            moves = self.env['account.move'].search(domain)
            record.account_move_ids = moves.ids

    @api.onchange("payment_type")
    def onchange_payment_type(self):
        self.endorsement_cheque = False

    @api.onchange("endorsement_cheque")
    def onchange_endorsement_cheque(self):
        self.journal_id = False
        self.endorse_partner_id = False

    def check_payment_amount(self):
        if self.payment_amount <= 0.0:
            raise UserError(_("Amount must be greater than zero!"))

    def check_pdc_account(self):
        if self.payment_type == 'receive_money':
            if not self.env.company.pdc_customer:
                raise UserError(_("Please Set PDC payment account for Customer!"))
            return self.env.company.pdc_customer.id
        else:
            if not self.env.company.pdc_vendor:
                raise UserError(_("Please Set PDC payment account for Supplier!"))
            return self.env.company.pdc_vendor.id

    def check_pdc_account_to_pass(self):
        if self.payment_type == 'receive_money':
            if not self.pdc_customer_pass:
                raise UserError(_("Please Set PDC Pass Account for Customer!"))
            return self.pdc_customer_pass.id
        else:
            if not self.pdc_vendor_pass:
                raise UserError(_("Please Set PDC Pass Account for Vendor!"))
            return self.pdc_vendor_pass.id

    def check_pdc_account_to_return(self):
        if self.payment_type == 'receive_money':
            if not self.env.company.pdc_customer_return:
                raise UserError(_("Please Set PDC Return Account for Customer!"))
            return self.env.company.pdc_customer_return.id
        else:
            if not self.env.company.pdc_vendor_return:
                raise UserError(_("Please Set PDC Return Account for Vendor!"))
            return self.env.company.pdc_vendor_return.id

    def check_pdc_account_to_hold(self):
        if self.payment_type == 'receive_money':
            if not self.env.company.pdc_customer_hold:
                raise UserError(_("Please Set PDC Hold Account for Customer!"))
            return self.env.company.pdc_customer_hold.id
        else:
            if not self.env.company.pdc_vendor_hold:
                raise UserError(_("Please Set PDC Hold Account for Vendor!"))
            return self.env.company.pdc_vendor_hold.id

    def get_partner_account(self):
        if self.payment_type == 'receive_money':
            return self.partner_id.property_account_receivable_id.id
        return self.partner_id.property_account_payable_id.id


    def get_debit_move_line(self, account):
        currency_company = self.company_id.currency_id
        currency = self.currency_id
        debit = self.payment_amount

        if currency_company != currency:
            debit = self.currency_id._convert(debit, currency_company, self.company_id, self.payment_date)

        return {
            'pdc_id': self.id,
            'currency_id': currency.id,
            'account_id': account,
            'amount_currency': self.payment_amount,
            'debit': debit,
            'ref': self.memo,
            'date': self.payment_date,
            'date_maturity': self.due_date,
        }

    def get_credit_move_line(self, account):
        currency_company = self.company_id.currency_id
        currency = self.currency_id
        credit = self.payment_amount

        if currency_company != currency:
            credit = self.currency_id._convert(credit, currency_company, self.company_id, self.payment_date)

        return {
            'pdc_id': self.id,
            'currency_id': currency.id,
            'account_id': account,
            'amount_currency': -self.payment_amount,
            'credit': credit,
            'ref': self.memo,
            'date': self.payment_date,
            'date_maturity': self.due_date,
        }

    def get_move_vals(self, debit_line, credit_line):
        if self.state in ['draft']:
            payment_date = self.payment_date
        else:
            payment_date = self.done_date
        ref = self.memo or ""
        journal = self.journal_id
        if self.endorsement_cheque:
            ref = _("Cheque Endorsement") + ref
            if not self.company_id.endorsement_journal_id:
                raise UserError(_("Check endorsement journal in settings"))
            journal = self.company_id.endorsement_journal_id
            debit_line.update({'name': ref})
            credit_line.update({'name': ref})
        # Create the move (journal entry)
        move_vals = {
            'pdc_id': self.id,
            'date': payment_date,
            'journal_id': journal.id,
            'currency_id': self.currency_id.id,
            'ref': ref,
            'line_ids': [(0, 0, debit_line), (0, 0, credit_line)]
        }
        return move_vals

    def action_register(self):
        self.check_payment_amount()

        if self.invoice_ids:
            list_amount_residuals = self.invoice_ids.mapped('amount_residual')
            amount = (self.currency_id.round(sum(list_amount_residuals)) if self.currency_id else
                      round(sum(list_amount_residuals), 2))

            # if self.payment_amount > amount:
            #     raise UserError(_("Payment amount is greater than total invoice/bill amount!"))
        if self.state == 'draft':
            pdc_account = self.check_pdc_account()
            partner_account = self.get_partner_account()
        elif self.state == 'returned':
            pdc_account = self.check_pdc_account_to_return()
            partner_account = self.check_pdc_account()
        elif self.state == 'hold':
            pdc_account = self.check_pdc_account_to_hold()
            partner_account = self.check_pdc_account()

        if self.payment_type == 'receive_money':
            move_line_vals_debit = self.get_debit_move_line(pdc_account)
            move_line_vals_credit = self.get_credit_move_line(partner_account)

            if self.endorsement_cheque:
                move_line_vals_debit.update({
                    "account_id": self.endorse_partner_id.property_account_payable_id.id,
                    "partner_id": self.endorse_partner_id.id
                })
        else:
            move_line_vals_debit = self.get_debit_move_line(partner_account)
            move_line_vals_credit = self.get_credit_move_line(pdc_account)


        move_line_vals_debit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

        })
        move_line_vals_credit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
        })

        move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
        deposit_move = self.env['account.move'].create(move_vals)

        self.write({'state': 'registered', 'deposit_move_id': deposit_move.id,
            'invoice_ids': [(6, 0, self.line_invoice_partial.mapped('invoice_id').ids)], 'invoice_ids': [(6, 0, self.line_invoice_partial.mapped('invoice_id').ids)]})
        self.deposit_move_id.action_post()
        self.write({
            'state': 'registered', 'deposit_move_id': deposit_move.id,
            'invoice_ids': [(6, 0, self.line_invoice_partial.mapped('invoice_id').ids)],
            'deposited_debit': self.deposit_move_id.line_ids.filtered(lambda x: x.debit > 0),
            'deposited_credit': self.deposit_move_id.line_ids.filtered(lambda x: x.credit > 0)
        })

    def action_endorse(self):
        if self.state != "registered" or not self.endorsement_cheque:
            return

        if self.deposit_move_id.state == "draft":
            self.deposit_move_id.action_post()

        return self.write({"state": "endorsed"})

    def action_returned(self):
        self.check_payment_amount()
        self.write({'state': 'returned'})

    def action_deposited(self):
        self.check_payment_amount()
        self.deposit_move_id.action_post()
        self.write({
            'deposited_debit': self.deposit_move_id.line_ids.filtered(lambda x: x.debit > 0),
            'deposited_credit': self.deposit_move_id.line_ids.filtered(lambda x: x.credit > 0)
        })

    def action_check_returned(self):
        if not self.done_date:
            raise UserError(_("Please set Done date For PDC Payment! to returned!"))
        move = self.env['account.move']
        self.check_payment_amount()
        if self.state == 'pass':
            return_account = self.check_pdc_account_to_return()
            pass_account = self.check_pdc_account_to_pass()
        elif self.state == 'registered':
            return_account = self.check_pdc_account_to_return()
            pass_account = self.check_pdc_account()
        else:
            raise UserError(_('Debit or credit move is not valid for returned.'))

        if self.payment_type == 'receive_money':
            move_line_vals_debit = self.get_debit_move_line(return_account)
            move_line_vals_credit = self.get_credit_move_line(pass_account)
        else:
            move_line_vals_debit = self.get_debit_move_line(pass_account)
            move_line_vals_credit = self.get_credit_move_line(return_account)

        move_line_vals_debit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

        })
        move_line_vals_credit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
        })

        move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
        move_id = move.create(move_vals)
        move_id.action_post()
        for record in self:
            if self.payment_type == 'receive_money':
                reconcel = record.deposited_credit.id
            else:
                reconcel = record.deposited_debit.id
            if record.line_invoice_partial:
                for line in record.line_invoice_partial:
                    move_line_id = self.env['account.move.line'].browse(reconcel)
                    move = self.env['account.move'].browse(line.invoice_id.id)
                    invoice_move = move.line_ids.filtered(lambda r: not r.reconciled and r.account_id.account_type in (
                        'liability_payable', 'asset_receivable'))
                    payment_move = move_line_id
                    amount_in_currency = line.partial_amount

                    if move.currency_id != move_line_id.company_currency_id:
                        amount_in_currency = move.currency_id._convert(
                            abs(line.partial_amount),
                            move_line_id.company_currency_id,
                            move.company_id,
                            move.invoice_date,
                        )
                    # 🚨 Skip if already reconciled
                    if move_line_id and move_line_id.reconciled:
                        move_line_id.remove_move_reconcile()

        self.write({
            'state': 'returned',
            'done_date': '',
        })


    def action_check_hold_chaque(self):
        if not self.done_date:
            raise UserError(_("Please set Done date For PDC Payment! to hold chaque!"))
        move = self.env['account.move']
        self.check_payment_amount()
        if self.state == 'registered':
            pdc_account = self.check_pdc_account()
            hold_account = self.check_pdc_account_to_hold()
        elif self.state == 'returned':
            pdc_account = self.check_pdc_account_to_return()
            hold_account = self.check_pdc_account_to_hold()
        else:
            raise UserError(_('Debit or credit move is not valid for this action.'))

        bank_account = self.journal_id._get_journal_inbound_outstanding_payment_accounts()
        bank_account = bank_account[0].id if bank_account else False

        if self.payment_type == 'receive_money':
            move_line_vals_debit = self.get_debit_move_line(hold_account)
            move_line_vals_credit = self.get_credit_move_line(pdc_account)

        else:
            move_line_vals_debit = self.get_debit_move_line(pdc_account)
            move_line_vals_credit = self.get_credit_move_line(hold_account)

        move_line_vals_debit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

        })
        move_line_vals_credit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
        })

        move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
        move_id = move.create(move_vals)
        move_id.action_post()

        for record in self:
            if self.payment_type == 'receive_money':
                reconcel = record.deposited_credit.id
            else:
                reconcel = record.deposited_debit.id
            if record.line_invoice_partial:
                for line in record.line_invoice_partial:
                    move_line_id = self.env['account.move.line'].browse(reconcel)
                    move = self.env['account.move'].browse(line.invoice_id.id)
                    invoice_move = move.line_ids.filtered(lambda r: not r.reconciled and r.account_id.account_type in (
                        'liability_payable', 'asset_receivable'))
                    payment_move = move_line_id
                    amount_in_currency = line.partial_amount

                    if move.currency_id != move_line_id.company_currency_id:
                        amount_in_currency = move.currency_id._convert(
                            abs(line.partial_amount),
                            move_line_id.company_currency_id,
                            move.company_id,
                            move.invoice_date,
                        )
                    # 🚨 Skip if already reconciled
                    if move_line_id and move_line_id.reconciled:
                        move_line_id.remove_move_reconcile()

        self.write({
            'state': 'hold',
            'done_date': '',
        })


    def action_check_reverse(self):
        if not self.done_date:
            raise UserError(_("Please set Done date For PDC Payment! to Replaced!"))
        move = self.env['account.move']
        if self.state == 'returned':
            account_credit = self.check_pdc_account_to_return()
            account_debit = self.get_partner_account()
            if self.payment_type == 'receive_money':
                move_line_vals_debit = self.get_debit_move_line(account_debit)
                move_line_vals_credit = self.get_credit_move_line(account_credit)
            else:
                move_line_vals_debit = self.get_debit_move_line(account_credit)
                move_line_vals_credit = self.get_credit_move_line(account_debit)

            move_line_vals_debit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

            })
            move_line_vals_credit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
            })

            move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
            move_id = move.create(move_vals)
            move_id.action_post()
        elif self.state == 'hold':
            account_credit = self.check_pdc_account_to_hold()
            account_debit = self.get_partner_account()
            if self.payment_type == 'receive_money':
                move_line_vals_debit = self.get_debit_move_line(account_debit)
                move_line_vals_credit = self.get_credit_move_line(account_credit)
            else:
                move_line_vals_debit = self.get_debit_move_line(account_credit)
                move_line_vals_credit = self.get_credit_move_line(account_debit)

            move_line_vals_debit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

            })
            move_line_vals_credit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
            })

            move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
            move_id = move.create(move_vals)
            move_id.action_post()
        elif self.state == 'pass':
            account_credit = self.check_pdc_account_to_pass()
            account_debit = self.get_partner_account()
            if self.payment_type == 'receive_money':
                move_line_vals_debit = self.get_debit_move_line(account_debit)
                move_line_vals_credit = self.get_credit_move_line(account_credit)
            else:
                move_line_vals_debit = self.get_debit_move_line(account_credit)
                move_line_vals_credit = self.get_credit_move_line(account_debit)

            move_line_vals_debit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

            })
            move_line_vals_credit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
            })

            move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
            move_id = move.create(move_vals)
            move_id.action_post()
        elif self.state == 'registered':
            account_credit = self.check_pdc_account()
            account_debit = self.get_partner_account()
            if self.payment_type == 'receive_money':
                move_line_vals_debit = self.get_debit_move_line(account_debit)
                move_line_vals_credit = self.get_credit_move_line(account_credit)
            else:
                move_line_vals_debit = self.get_debit_move_line(account_credit)
                move_line_vals_credit = self.get_credit_move_line(account_debit)

            move_line_vals_debit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

            })
            move_line_vals_credit.update({
                "partner_id": self.partner_id.id,
                "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
            })

            move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
            move_id = move.create(move_vals)
            move_id.action_post()
        else:
            raise UserError(_('Debit or credit move is not valid for this action.'))

        for record in self:
            if self.payment_type == 'receive_money':
                reconcel = record.deposited_credit.id
            else:
                reconcel = record.deposited_debit.id
            if record.line_invoice_partial:
                for line in record.line_invoice_partial:
                    move_line_id = self.env['account.move.line'].browse(reconcel)
                    move = self.env['account.move'].browse(line.invoice_id.id)
                    invoice_move = move.line_ids.filtered(lambda r: not r.reconciled and r.account_id.account_type in (
                        'liability_payable', 'asset_receivable'))
                    payment_move = move_line_id
                    amount_in_currency = line.partial_amount

                    if move.currency_id != move_line_id.company_currency_id:
                        amount_in_currency = move.currency_id._convert(
                            abs(line.partial_amount),
                            move_line_id.company_currency_id,
                            move.company_id,
                            move.invoice_date,
                        )
                    # 🚨 Skip if already reconciled
                    if move_line_id :
                        move_line_id.remove_move_reconcile()
                        move_line_id.blocked = True
                        self.deposit_move_id.state = 'replaced'
        self.write({'state': 'reverse'})


    ########### Cron Job Fun
    @api.model
    def create_change_notifications(self):
        today = date.today()
        pdc_records = self.search([('due_date', '<', today), ('state', 'not in', ('pass', 'reverse'))])

        for record in pdc_records:
            # Check if a notification already exists for this partner, check number, and today's date
            existing_notification = self.env['change.notification'].search([
                ('chech_no', '=', record.reference),
                ('date', '=', today)
            ], limit=1)

            if not existing_notification:
                # Create the change.notification record
                notification = self.env['change.notification'].create({
                    'notification': f"Notification for {record.partner_id.name}",
                    'date': today,
                    'chech_no': record.reference,
                    'chech_date': record.due_date,
                    'chech_amount': record.payment_amount,
                    'chech_status': record.state,
                    'note': record.memo,
                })

                Attachment = self.env['ir.attachment']
                attachments = Attachment.search([
                    ('res_model', '=', 'pdc.wizard'),
                    ('res_id', '=', record.id),
                ])
                for attachment in attachments:
                    attachment.copy({
                        'res_model': 'change.notification',
                        'res_id': notification.id,
                })

    @api.model
    def update_change_notification(self):
        today = date.today()
        pdc_records = self.search([('due_date', '<', today), ('state', '!=', 'pass')])
        for record in pdc_records:
            existing_notification = self.env['change.notification'].search([
                ('chech_no', '=', record.reference)], limit=1)

            if existing_notification:
                existing_notification.write({
                    'chech_date': record.due_date,
                    'chech_amount': record.payment_amount,
                    'chech_status': record.state,
                    'note': record.memo,
                })

    @api.model
    def delete_old_notifications(self):
        today = date.today()
        old_notifications = self.env['change.notification'].search([('date', '<=', today)])
        if old_notifications:
            old_notifications.unlink()


    def action_check_pass(self):
        today = date.today()
        if not self.done_date:
            raise UserError(_("Please set Done date For PDC Payment!"))
        move = self.env['account.move']
        self.check_payment_amount()
        if self.state == 'registered':
            pdc_account = self.check_pdc_account()
            pass_account = self.check_pdc_account_to_pass()
        elif self.state == 'returned':
            pdc_account = self.check_pdc_account_to_return()
            pass_account = self.check_pdc_account_to_pass()
        elif self.state == 'hold':
            pdc_account = self.check_pdc_account_to_hold()
            pass_account = self.check_pdc_account_to_pass()
        else:
            raise UserError(_('Invalid operation: Debit or credit move is not allowed for this action.'))

        bank_account = self.journal_id._get_journal_inbound_outstanding_payment_accounts()
        bank_account = bank_account[0].id if bank_account else False

        if self.payment_type == 'receive_money':
            move_line_vals_debit = self.get_debit_move_line(pass_account)
            move_line_vals_credit = self.get_credit_move_line(pdc_account)

        else:
            move_line_vals_debit = self.get_debit_move_line(pdc_account)
            move_line_vals_credit = self.get_credit_move_line(pass_account)

        move_line_vals_debit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC PaymentCheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"

        })
        move_line_vals_credit.update({
            "partner_id": self.partner_id.id,
            "name": f"PDC Payment Cheque: {self.reference or ''} / {self.partner_id.name or ''}{self.memo or ''}"
        })

        move_vals = self.get_move_vals(move_line_vals_debit, move_line_vals_credit)
        move_id = move.create(move_vals)
        move_id.action_post()

        self.write({
            'state': 'pass',
            'done_date': '',
            'check_cleared': True,
        })
        self.action_partial_reconcile()

    @api.model
    def cron_job_action_check_pass(self):
        _logger.info(">>> Running cron_job_action_check_pass")
        today = date.today()
        # Search for registered PDCs
        pdc_records = self.env['pdc.wizard'].search([('state', '=', 'registered')])
        _logger.info("Found %s PDC records", len(pdc_records))

        for record in pdc_records:
            if not record.done_date:
                record.done_date = today
            if record.due_date <= today:
                record.check_payment_amount()
                pdc_account = record.check_pdc_account()
                pass_account = record.check_pdc_account_to_pass()

                if record.payment_type == 'receive_money':
                    move_line_vals_debit = record.get_debit_move_line(pass_account)
                    move_line_vals_credit = record.get_credit_move_line(pdc_account)
                else:
                    move_line_vals_debit = record.get_debit_move_line(pdc_account)
                    move_line_vals_credit = record.get_credit_move_line(pass_account)

                move_line_vals_debit.update({
                    "partner_id": record.partner_id.id,
                    "name": f"PDC PaymentCheque: {record.reference or ''} / {record.partner_id.name or ''}{record.memo or ''}"
                })
                move_line_vals_credit.update({
                    "partner_id": record.partner_id.id,
                    "name": f"PDC Payment Cheque: {record.reference or ''} / {record.partner_id.name or ''}{record.memo or ''}"
                })

                move_vals = record.get_move_vals(move_line_vals_debit, move_line_vals_credit)
                move_id = self.env['account.move'].create(move_vals)
                move_id.action_post()

                record.write({
                    'state': 'pass',
                    'done_date': '',
                    'check_cleared': True,
                })
                record.action_partial_reconcile()

    @api.model
    def notify_customer_due_date(self):
        if not self.env.company.is_cust_due_notify:
            return

        notify_dates = []
        for day in range(1, 6):
            notify_day = getattr(self.env.company, f'notify_on_{day}', False)
            if notify_day:
                notify_dates.append(fields.Date.today() + timedelta(days=int(notify_day) * -1))

        records = self.search([
            ('payment_type', '=', 'receive_money'),
            ('due_date', 'in', notify_dates)
        ])

        for record in records:
            self._send_notifications(record, 'customer')

    @api.model
    def notify_vendor_due_date(self):
        if not self.env.company.is_vendor_due_notify:
            return

        notify_dates = []
        for day in range(1, 6):
            notify_day = getattr(self.env.company, f'notify_on_{day}_vendor', False)
            if notify_day:
                notify_dates.append(fields.Date.today() + timedelta(days=int(notify_day) * -1))

        records = self.search([
            ('payment_type', '=', 'send_money'),
            ('due_date', 'in', notify_dates)
        ])

        for record in records:
            self._send_notifications(record, 'vendor')

    def _send_notifications(self, record, partner_type):
        is_notify_to_partner = getattr(self.env.company, f'is_notify_to_{partner_type}')
        is_notify_to_user = getattr(self.env.company,
                                    f'is_notify_to_user_{partner_type}' if partner_type == 'vendor' else 'is_notify_to_user')
        user_ids = getattr(self.env.company,
                           f'sh_user_ids_{partner_type}' if partner_type == 'vendor' else 'sh_user_ids')

        if is_notify_to_partner:
            template = self.env.ref('tanweer_pdc.tanweer_pdc_company_to_customer_notification_1')
            template.send_mail(record.id, force_send=True)

        if is_notify_to_user and user_ids:
            emails = user_ids.mapped('partner_id.email')
            if emails:
                base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')
                view_id = self.env.ref('tanweer_pdc.tanweer_pdc_payment_form_view').id
                url = f"{base_url}/web#id={record.id}&model=pdc.wizard&view_type=form&view_id={view_id}"

                template = self.env.ref('tanweer_pdc.tanweer_pdc_company_to_int_user_notification_1')
                template.with_context(customer_url=url).send_mail(
                    record.id,
                    email_values={'email_to': ','.join(emails)},
                    force_send=True
                )

    def action_state_cancel(self):
        for record in self:
            if record.state in 'pass':
                raise UserError(_('Only  return and register state PDC can be cancel'))
            moves = self.env['account.move'].search([('pdc_id', '=', record.id)])
            for move in moves:
                if move.state == "replaced":
                    move.state = 'posted'
                move.button_draft()
                move.line_ids.unlink()
                move.unlink()

            record.write({
                'state': 'cancel',
                'done_date': False
            })

    def action_state_draft(self):
        for record in self:
            if record.state in 'pass':
                raise UserError(_('Only  return and register state PDC can be reset to draft'))

            moves = self.env['account.move'].search([('pdc_id', '=', record.id)])
            for move in moves:
                if move.state == "replaced":
                    move.state = 'posted'
                move.button_draft()
                move.line_ids.unlink()
                move.unlink()

            record.write({
                'state': 'draft',
                'done_date': False
            })

    def action_state_register(self):
        if not self:
            return

        if len(set(self.mapped('state'))) > 1:
            raise UserError(_("States must be same!"))

        if self[0].state != 'draft':
            raise UserError(_("Only Draft state PDC check can switch to Register state!"))

        for record in self:
            record.action_register()

    def action_state_return(self):
        if not self:
            return

        if len(set(self.mapped('state'))) > 1:
            raise UserError(_("States must be same!"))

        if self[0].state != 'registered':
            raise UserError(_("Only Register state PDC check can switch to return state!"))

        for record in self:
            record.action_returned()


    amount_in_word = fields.Char(string="Amount In Word", store=True, compute="_compute_check_amount_in_words")

    @api.depends('currency_id', 'payment_amount')
    def _compute_check_amount_in_words(self):
        for pay in self:
            if pay.currency_id:
                pay.amount_in_word = pay.currency_id.amount_to_text(pay.payment_amount)
            else:
                pay.amount_in_word = False


    @api.model
    def default_get(self, fields):
        res = super().default_get(fields)
        copied_id = self.env.context.get('default_copied_pdc_id')
        if copied_id:
            pdc = self.env['pdc.wizard'].browse(copied_id)
            res.update({
                'copied_pdc_id': pdc.id,
            })
        return res


class BankCustomerAccount(models.Model):
    _name = 'bank.customer.account'
    _description = 'BankCustomerAccount'

    name = fields.Char(string="Bank Name", required=True)
    code = fields.Char(string="Bank Code", required=True)

    _sql_constraints = [
        ('unique_name', 'unique(name)', 'The bank name must be unique!'),
        ('unique_code', 'unique(code)', 'The bank code must be unique!')
    ]

    @api.constrains('name', 'code')
    def _check_no_duplicates(self):
        for record in self:
            # Check if there's already a record with the same name or code
            duplicate = self.search([
                ('id', '!=', record.id),  # Ensure the search excludes the current record
                '|',  # OR condition
                ('name', '=', record.name),
                ('code', '=', record.code)
            ])
            if duplicate:
                raise ValidationError("Duplicate bank name or code is not allowed.")

class PDCWizardTransient(models.TransientModel):
    _name = "pdc.wizard.transient"
    _description = "PDC Wizard Transient"



    payment_type = fields.Selection([
        ('receive_money', 'Receive Money'),
        ('send_money', 'Send Money')
    ], string="Payment Type", default='receive_money')

    payment_method_line_id = fields.Many2one('account.payment.method.line', string='Payment Method',
        readonly=False, store=True,
        compute='_compute_payment_method_line_id',
        domain="[('id', 'in', available_payment_method_line_ids)]",
        help="Manual: Pay or Get paid by any method outside of Odoo.\n"
        "Payment Providers: Each payment provider has its own Payment Method. Request a transaction on/to a card thanks to a payment token saved by the partner when buying or subscribing online.\n"
        "Check: Pay bills by check and print it from Odoo.\n"
        "Batch Deposit: Collect several customer checks at once generating and submitting a batch deposit to your bank. Module account_batch_payment is necessary.\n"
        "SEPA Credit Transfer: Pay in the SEPA zone by submitting a SEPA Credit Transfer file to your bank. Module account_sepa is necessary.\n"
        "SEPA Direct Debit: Get paid in the SEPA zone thanks to a mandate your partner will have granted to you. Module account_sepa is necessary.\n")
    available_payment_method_line_ids = fields.Many2many('account.payment.method.line', compute='_compute_payment_method_line_fields')

    bank_Cheque = fields.Many2one(
        comodel_name='res.bank',
        string='Name Bank Cheque',
        required=False)

    payment_difference = fields.Monetary(
        compute='_compute_payment_difference')

    partner_id = fields.Many2one('res.partner', string="Customer/Vendor")

    payment_amount = fields.Monetary("Payment Amount" , currency_field='currency_id',)

    invoice_amount = fields.Monetary("Invoice Amount",currency_field='currency_id',)

    currency_id = fields.Many2one('res.currency', string="Currency",
                                  default=lambda self: self.env.company.currency_id)
    reference = fields.Char("Cheque Reference")
    journal_id = fields.Many2one('account.journal', string="Payment Journal",
                                 domain=[('type', '=', 'bank')]
                                 ,default=lambda self: self.env['account.journal'].search([('name', '=', 'Bank')], limit=1))
    payment_date = fields.Date("Payment Date", default=fields.Date.today())
    due_date = fields.Date("Due Date")
    memo = fields.Char("Memo")
    agent = fields.Char("Agent")

    attachment_ids = fields.Many2many('ir.attachment', string='Cheque Image')

    invoice_id = fields.Many2one('account.move', string="Invoice/Bill")



    state = fields.Selection([
        ('draft', 'Draft'),
        ('registered', 'Registered'),
        ('pass', 'Pass'),
        ('returned', 'Returned'),
        ('hold', 'Hold'),
        ('Replace', 'replace'),
    ], string="State", default='draft', tracking=True)

    @api.onchange("payment_type")
    def onchange_payment_type(self):
        self.state = 'draft'  # Reset state when payment type is changed


    def action_create_pdc(self):
        # Validate fields before proceeding
        if not self.partner_id or self.payment_amount <= 0:
            raise UserError(_("Please specify a partner and a positive payment amount."))

        # Create the PDC record (for example, a new `account.move` or custom model)
        pdc_vals = {
            'payment_type': self.payment_type,
            'partner_id': self.partner_id.id,
            'payment_amount': self.payment_amount,
            'currency_id': self.currency_id.id,
            'reference': self.reference,
            'journal_id': self.journal_id.id,
            'payment_date': self.payment_date,
            'due_date': self.due_date,
            'memo': self.memo,
            'bank_id': self.bank_Cheque.id,
            'state': 'draft',
            'invoice_id': self.invoice_id.id,
            'invoice_ids': [(6, 0, [self.invoice_id.id])],

        }

        # If you want to create an `account.move` or any custom model, this is where you'd call it
        pdc_record = self.env['pdc.wizard'].create(pdc_vals)  # Example: create a custom `pdc.record`
        pdc_record.action_register()
        pdc_record.action_partial_reconcile()

        # After creating the record, update the wizard state or take other actions
        self.write({
            'state': 'registered',  # Or update other fields
        })

        # Return the PDC record or any action needed (this could be a redirect to the created record)
        return


    @api.depends('payment_type', 'journal_id', 'currency_id')
    def _compute_payment_method_line_fields(self):
        for wizard in self:
            if wizard.journal_id:
                wizard.available_payment_method_line_ids = wizard.journal_id._get_available_payment_method_lines(wizard.payment_type)
            else:
                wizard.available_payment_method_line_ids = False

    @api.depends('payment_type', 'journal_id')
    def _compute_payment_method_line_id(self):
        for wizard in self:
            if wizard.journal_id:
                available_payment_method_lines = wizard.journal_id._get_available_payment_method_lines(wizard.payment_type)
            else:
                available_payment_method_lines = False

            # Select the first available one by default.
            if available_payment_method_lines:
                wizard.payment_method_line_id = available_payment_method_lines[0]._origin
            else:
                wizard.payment_method_line_id = False


    @api.depends('payment_amount')
    def _compute_payment_difference(self):
        for wizard in self:
            wizard.payment_difference = wizard.invoice_amount - wizard.payment_amount


class InvoiceToReconcile(models.Model):
    _name = 'invoice.to.reconcile'
    _description = 'Invoice To Reconcile'

    pdc_reconcile_partial = fields.Many2one(
        comodel_name='pdc.wizard',
        string='Pdc_reconcile_partial',
        required=False)
    payment_type = fields.Selection([
        ('receive_money', 'Receive Money'),
        ('send_money', 'Send Money')
    ], string="Payment Type", related='pdc_reconcile_partial.payment_type', store=True)

    invoice_date_due = fields.Date(
        string='Invoice Date Due', related="invoice_id.invoice_date_due",
        required=False)

    partner_id = fields.Many2one('res.partner', string="Customer/Vendor", tracking=True , related="pdc_reconcile_partial.partner_id" ,store=True)

    invoice_id = fields.Many2one(
        comodel_name='account.move',
        string='Invoice_id',
        required=False)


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

    total_amount_residual = fields.Float(
        string='Total residual Amount', related="pdc_reconcile_partial.total_amount_invoice_amount",
        required=False)

    @api.depends('payment_type', 'partner_id')
    def compute_account_moves(self):
        for record in self:
            record.invoice_id = False
            domain = [
                ('partner_id', '=', record.partner_id.id),
                ('payment_state', '!=', 'paid'),
                ('amount_residual', '!=', 0.0),
                ('state', '=', 'posted')
            ]

            if record.payment_type == 'receive_money':
                domain.extend([('move_type', '=', 'out_invoice')])
            else:
                domain.extend([('move_type', '=', 'in_invoice')])

            moves = self.env['account.move'].search(domain)
            record.invoice_id = moves.ids


    @api.model
    def create(self, vals):
        if not vals.get('invoice_id'):
            # Skip creating the record if invoice_id is empty
            return self.env['invoice.to.reconcile']
        return super().create(vals)
