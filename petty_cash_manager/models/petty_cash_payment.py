from odoo import models, fields, Command, api , _
from odoo.exceptions import UserError, ValidationError


class PettyCashPayment(models.Model):
    _name = 'petty.cash.payment'
    _description = 'Petty Cash Payment'
    _inherit = ['mail.thread', 'mail.activity.mixin']


    name = fields.Char(string='Reference', required=True, copy=False, readonly=True, default=lambda self: _('New'))
    user_approval = fields.Many2one('res.users', string="User Approval ", required=True)
    employee_petty = fields.Many2one('hr.employee', string="Employee", required=True)
    employee_request = fields.Many2one('petty.cash.request', string="Employee Request")
    employee_card = fields.Many2one('petty.cash.card', string="Employee Card")
    journal_id = fields.Many2one('account.journal', string='Petty Cash Journal', related="employee_card.journal_id")
    account_move_id = fields.Many2one('account.move', string="Account Move", readonly=True)

    account_move_line_ids = fields.One2many(
        comodel_name='account.move.line',
        inverse_name='petty_cash_id',
        string=' account move line',
        required=False)
    move_line_number = fields.Integer(
        string='Move Line Number', compute="_compute_account_move_line_id",
        required=False)


    employee_submission = fields.Many2one('petty.cash.submission', string="Employee submission")
    expense_details = fields.One2many('petty.cash.expense.line', 'submission_payment_id', string="Expense Details")

    account_id = fields.Many2one(string="Account " , comodel_name='account.account',
        store=True, readonly=False,
        domain="[('account_type', 'in', ('asset_receivable', 'liability_payable', 'asset_cash', 'liability_credit_card')), ('company_id', '=', company_id)]",
       )
    account_receive = fields.Many2one(
        comodel_name='account.account',
        string="Payment Account",
        store=True, readonly=False,
        # domain="[('account_type', 'in', ('asset_receivable', 'liability_payable', 'asset_cash', 'liability_credit_card')), ('company_id', '=', company_id)]",
        help="Petty cash Payment Account (Select Payment Account from char of account to pay to this petty cash for this Employee)",
    )
    payment_type = fields.Selection([('send', 'Send'), ('receive', 'Receive')], string="Payment Type", required=True)
    amount = fields.Monetary(string="Amount", required=True)
    payment_date = fields.Date(string="Payment Date", default=fields.Date.context_today)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirm', 'Confirmed'),
        ('done', 'Done'),
        ('cancel', 'Cancelled')], string='Status', readonly=True, default='draft' ,tracking=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.user.company_id.id, string="Company")
    currency_id = fields.Many2one('res.currency', string="Currency", required=True , default=lambda self: self.env.ref('base.AED'))

    # total_send = fields.Monetary(string="Total Send", compute="_compute_totals",store=True)
    # total_receive = fields.Monetary(string="Total Receive", compute="_compute_totals",store=True)

    # @api.depends('amount')
    # def _compute_totals(self):
    #     for record in self:
    #         send_records = record.amount.filtered(lambda r: r.payment_type == 'send')
    #         receive_records = record.amount.filtered(lambda r: r.payment_type == 'receive')
    #         record.total_send = sum(send_records.mapped('amount'))
    #         record.total_receive = sum(receive_records.mapped('amount'))

    #
    # @api.depends('employee_submission')
    # def _compute_submission(self):
    #     for rec in self:
    #         list = []  # Initialize list
    #         for record in rec.employee_submission:
    #             print("Processing record:", record.id)  # Debug
    #             if record.expense_details:
    #                 for expense in record.expense_details:
    #                     print("Adding expense:", expense.id)  # Debug
    #                     list.append({
    #                         'submission_id': expense.submission_id.id,
    #                         'tax_id': record.tax_id.id,
    #                         'discount': record.discount,
    #                         'amount_Tax': record.amount_Tax,
    #                         'amount_total': record.amount_total,
    #                         'amount': record.amount,
    #                         'reference': record.reference,
    #                     })
    #         print("Final list to assign:", list)  # Debug
    #         if list:
    #             rec.expense_details = [(0, 0, line) for line in list]




    @api.depends('account_move_line_ids')
    def _compute_account_move_line_id(self):
        for rec in self:
            rec.move_line_number = len(rec.account_move_line_ids)


    @api.model
    def create(self, vals):
        if vals.get('name', _('New')) == _('New'):
            vals['name'] = self.env['ir.sequence'].next_by_code('petty.cash.payment') or _('New')
        result = super(PettyCashPayment, self).create(vals)
        return result

    def confirm_payment(self):
        if self.payment_type == 'receive':
            if not self.account_receive:
                raise ValidationError("Please Add Payment Account")
            self.validate_request_payment()
        else:
            self.action_approve_submission()
        self.state = 'confirm'

    def action_open_move_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Account Move Lines',
            'view_mode': 'tree,form',
            'res_model': 'account.move.line',
            'domain': [('id', 'in', self.account_move_line_ids.ids)],
            'target': 'current',
        }

    def validate_payment(self):
        self.state = 'done'

    def validate_request_payment(self):
        self.ensure_one()
        self.state = 'done'

        # Ensure accounts exist
        cash_account = self.env['account.account'].search([('id', '=', self.account_receive.id)], limit=1)
        expense_account = self.env['account.account'].search([('id', '=', self.account_id.id)], limit=1)
        if not cash_account or not expense_account:
            raise ValueError("Cash or expense account not found. Please verify the accounts.")

        # Determine debit and credit accounts based on payment type
        if self.payment_type == 'receive':
            debit_account = expense_account.id
            credit_account = cash_account.id
        else:
            debit_account = cash_account.id
            credit_account = expense_account.id

        # Retrieve petty cash journal
        # petty_cash_journal = self.env['account.journal'].search([('name', '=', 'petty cash')], limit=1)
        if not self.journal_id:
            raise ValueError("Petty Cash journal not found. Please ensure it exists.")

        # Create the journal entry
        move = self.env['account.move'].create({
            'journal_id': self.journal_id.id,
            'date': self.payment_date,
            'ref': f"Petty Cash Request: {self.name} - {self.employee_request.follow } - {self.employee_request.note}",
            'company_id':self.company_id.id,
            'line_ids': [
                (0, 0, {
                    'account_id': debit_account,
                    'name': f"Petty Cash Request: {self.name} - {self.employee_request.follow } - {self.employee_request.note}",  # Use employee name instead of employee_requestself.name,
                    'debit': self.amount,
                    'currency_id': self.currency_id.id,
                }),
                (0, 0, {
                    'account_id': credit_account,
                    'name': f"{self.name} - {self.employee_request.follow } - {self.employee_request.note}",
                    'credit': self.amount,
                    'currency_id': self.currency_id.id,
                }),
            ]
        })
        # Post the move
        move.action_post()

        # Update related employee request state
        for rec in self:
            rec.employee_request.action_pay()

    def action_approve_submission(self):
        self.ensure_one()
        self.state = 'done'
        for rec in self.expense_details:
            if not rec.account_id:
                raise ValidationError("Please select an Expense Account in all lines.")

        # Ensure cash account exists and belongs to the current user's company
        cash_account = self.env['account.account'].search([('id', '=', self.account_id.id)], limit=1)
        if not cash_account or cash_account.company_id != self.env.user.company_id:
            raise UserError("The cash account must belong to the current user's company.")

        # Determine account for payment type
        if self.payment_type == 'send':
            account = cash_account.id
        else:
            raise UserError("Unsupported payment type. Only 'send' is implemented.")

        # Initialize move line and total amount
        total_amount = 0.0
        move_lines = []

        # Loop through the expense details

        for record in self.expense_details:
            # Ensure account compatibility
            if record.account_id.company_id != self.env.user.company_id:
                raise UserError(
                    f"The account '{record.account_id.name}' must belong to the current user's company."
                )

            if not self.journal_id:
                raise UserError("Petty Cash journal not found. Please ensure it exists.")

            # Calculate tax line if applicable
            if record.tax_id:
                tax_amount_for_line = record.amount_Tax  # Ensure this is correctly calculated
                tax_account = record.category_id.account_tax_id  # Get the tax account from the category

                if not tax_account:
                    raise UserError(f"No tax account found for tax '{record.tax_id.name}'.")

                move = self.env['account.move'].create({
                    'journal_id': self.journal_id.id,
                    'date': record.date,
                    'ref': f"{record.reference} - {record.description}",
                    'line_ids': [(0, 0, line) for line in [
                        # Credit petty cash account
                        {
                            'account_id': account,
                            'name': record.description,
                            'petty_cash_id': self.id,
                            'credit': record.amount_total,
                            'ref': record.reference,
                            'currency_id': self.currency_id.id,
                            'date': record.date,
                            'date_maturity': record.date,
                        },
                        # Debit expense account
                        {
                            'account_id': record.account_id.id,
                            'name': record.description,
                            'petty_cash_id': self.id,
                            'debit': record.amount,
                            'ref': record.reference,
                            'partner_id': record.partner_id.id,
                            'currency_id': self.currency_id.id,
                            'analytic_distribution': {
                                record.analytic_account_id.id: 100.0
                            } if record.analytic_account_id.id else {},
                            'date': record.date,
                            'date_maturity': record.date,
                            'tax_ids': [(6, 0, record.tax_id.ids)],  # ← Let Odoo handle the tax line
                        }
                    ]],
                    'company_id': self.env.user.company_id.id,
                })
                move.action_post()
                for line in move.line_ids.filtered('tax_line_id'):
                    line.name = f"{line.tax_line_id.name} - Ref {line.ref or ''}"

            else:
                # No tax case
                try:
                    move = self.env['account.move'].create({
                        'journal_id': self.journal_id.id,
                        'date': record.date,
                        'ref': f"{record.reference} - {record.description}",
                        'line_ids': [(0, 0, line) for line in [
                            # Credit petty cash account
                            {
                                'account_id': account,
                                'name': record.description,
                                'petty_cash_id': self.id,
                                'credit': record.amount_total,
                                'ref': record.reference,
                                'currency_id': self.currency_id.id,
                                'date': record.date,
                                'date_maturity': record.date,
                            },
                            # Debit expense account
                            {
                                'account_id': record.account_id.id,
                                'name': record.description,
                                'petty_cash_id': self.id,
                                'debit': record.amount,
                                'partner_id': record.partner_id.id,
                                'ref': record.reference,
                                'currency_id': self.currency_id.id,
                                'analytic_distribution': {
                                    record.analytic_account_id.id: 100.0
                                } if record.analytic_account_id.id else {},
                                'date': record.date,
                                'date_maturity': record.date,
                            }
                        ]],
                        'company_id': self.env.user.company_id.id,
                    })
                    move.action_post()
                except Exception as e:
                    raise UserError(f"Failed to post accounting move without tax: {e}")

        # Ensure the petty cash journal exists


        for rec in self:
            rec.employee_submission.action_submit()
        #
        # # Update the employee card balance
        # for card in self.employee_card:
        #     if card.open_balance is not None:
        #         card.open_balance -= total_amount  # Ensure consistent balance updates
        #     else:
        #         raise UserError("The field 'open_balance' is missing in the model.")
        #
        #



class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    petty_cash_id = fields.Many2one(
        comodel_name="petty.cash.payment", string="Petty Cash", copy=False, index=True
    )

class AccountMove(models.Model):
    _inherit = "account.move"

    def action_update_tax_lines(self):
        for move in self:
            for line in move.line_ids:
                if line.tax_line_id:
                    line.name = f"{line.tax_line_id.name} - Ref {line.ref or ''} - Invoice {move.ref or ''}"


