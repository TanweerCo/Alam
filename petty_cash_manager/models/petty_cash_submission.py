from odoo import models, fields, api, _
from datetime import date
from odoo.exceptions import UserError, ValidationError


class PettyCashSubmission(models.Model):
    _name = 'petty.cash.submission'
    _description = 'Petty Cash Submission'
    _inherit = ['mail.thread', 'mail.activity.mixin']


    name = fields.Char(string="Submission Reference", required=True, readonly=True,
                       default=lambda self: _('New'), copy=False)
    # code_petty_cash = fields.Char(string="Petty Cash Code", related="petty_cash_request_id.request_code")

    petty_cash_id = fields.Many2one('petty.cash.card',
                                            string="Petty Cash Card", required=True)

    payment_type = fields.Selection([('send', 'Send'), ('receive', 'Receive')], default="send", string="Payment Type",
                                    required=True)
    user_approval = fields.Many2one('res.users', string="User Approval ", required=True)


    submission_date = fields.Date(string="Submission Date", default=date.today(), required=True)
    total_spent = fields.Float(string="Total Amount Spent", compute="_compute_amount", store=True, readonly=True)
    remaining_amount = fields.Float(string="Remaining Amount", compute="_compute_remaining_amount", store=True)
    opening_balance = fields.Float(string="Remaining Amount",compute="_compute_opening_balance" , store=True)
    expense_details = fields.One2many('petty.cash.expense.line', 'submission_id', string="Expense Details")
    state = fields.Selection([('draft', 'Draft'), ('submitted', 'Submitted'), ('approved', 'Approved')],
                             default='draft')
    journal_entry_id = fields.Many2one('account.move', string="Journal Entry", readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.user.company_id.id, string="Company")
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.ref('base.AED'))

    @api.depends('expense_details', 'expense_details.amount_total')
    def _compute_amount(self):
        for sheet in self:
            sheet.total_spent = sum([line.amount_total for line in sheet.expense_details])

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('petty.cash.submission') or _('New')
        res = super(PettyCashSubmission, self).create(vals_list)
        return res

    def copy_data(self, default=None):
        default = dict(default or {})
        return super().copy_data(default)

    @api.depends('petty_cash_id.open_balance', 'total_spent')
    def _compute_remaining_amount(self):
        for rec in self:
            rec.remaining_amount = rec.petty_cash_id.open_balance - rec.total_spent
    @api.depends('petty_cash_id')
    def _compute_opening_balance(self):
        for rec in self:
            rec.opening_balance = rec.petty_cash_id.open_balance

    def action_submit(self):
        self.state = 'approved'

    def action_submit_payment(self):
        self.state = 'submitted'
        for record in self:
            if not record.expense_details:
                raise ValidationError("Please add expense details.")

        # Loop through each record (self could be multiple records)
        for rec in self:
            # Initialize the list to hold expense details
            expense_details_list = []

                # Loop through each expense detail in the current record
            for record in rec.expense_details:
                # Append each expense detail as a new record to the list
                expense_details_list.append((0, 0, {
                     'tax_id': [(6, 0, record.tax_id.ids)],
                    'discount': record.discount,
                    'amount_Tax': record.amount_Tax,
                    'amount_total': record.amount_total,
                    'amount': record.amount,
                    'reference': record.reference,
                    'analytic_account_id': record.analytic_account_id.id,
                    'account_id': record.account_id.id,
                    'description': record.description,
                    'date': record.date,
                    'category_id': record.category_id.id,
                    'currency_id': record.currency_id.id,
                    'company_id': record.company_id.id,
                    'partner_id': record.partner_id.id,
                }))

            # Create a new petty cash payment record
            payment = self.env['petty.cash.payment'].create({
                'user_approval': rec.user_approval.id,
                'account_id': rec.petty_cash_id.account_id.id,
                'amount': rec.total_spent,
                'payment_type': rec.payment_type,
                'currency_id': rec.currency_id.id,
                'employee_petty': rec.petty_cash_id.employee_id.id,
                'employee_submission': rec.id,  # Link to the current record
                'employee_card': rec.petty_cash_id.id,
                'expense_details': expense_details_list,  # Pass the list of expense details
            })

            Attachment = self.env['ir.attachment']
            # Find all attachments related to this petty cash submission
            attachments = Attachment.search([
                ('res_model', '=', 'petty.cash.submission'),
                ('res_id', '=', rec.id),
            ])
            # Link each attachment to the target petty cash payment record
            for attachment in attachments:
                attachment.copy({
                    'res_model': 'petty.cash.payment',
                    'res_id': payment.id,  # Use payment.id instead of payment
                })


class PettyCashExpenseLine(models.Model):
    _name = 'petty.cash.expense.line'
    _description = 'Petty Cash Expense Line'

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        default=lambda self: self.env.company,
        required=True
    )

    currency_id = fields.Many2one(
        related='company_id.currency_id',
        store=True,
        readonly=True
    )

    submission_id = fields.Many2one(
        'petty.cash.submission',
        string="Submission Reference",
        ondelete='cascade'
    )

    submission_payment_id = fields.Many2one(
        'petty.cash.payment',
        string="Payment Reference"
    )

    date = fields.Date(string="Date", required=True)
    reference = fields.Char(string="REF", required=True)
    description = fields.Char(string="Description", required=True)

    category_id = fields.Many2one(
        'petty.cash.category',
        string='Category'
    )

    partner_id = fields.Many2one(
        'res.partner',
        string='Partner'
    )

    analytic_account_id = fields.Many2one(
        'account.analytic.account',
        string='Analytic Account'
    )

    # ✅ CORRECT ACCOUNT FIELD (LIKE JOURNAL ITEMS)
    account_id = fields.Many2one(
        'account.account',
        string='Expense Account',
        required=True,
        domain="[('deprecated', '=', False), ('company_id', '=', company_id)]"
    )

    tax_id = fields.Many2many(
        'account.tax',
        string="Taxes",
        domain=[('type_tax_use', '=', 'purchase')]
    )

    discount = fields.Float(
        string="Discount (%)",
        digits='Discount'
    )

    amount = fields.Float(
        string="Amount Without Tax",
        required=True
    )

    amount_Tax = fields.Float(
        string="Total Tax",
        compute='_compute_amount',
        store=True
    )

    amount_total = fields.Monetary(
        string="Total",
        compute='_compute_amount',
        store=True
    )

    @api.onchange('category_id')
    def _onchange_category_id(self):
        for line in self:
            if line.category_id and line.category_id.expense_account_id:
                line.account_id = line.category_id.expense_account_id

    @api.model
    def create(self, vals):
        if not vals.get('account_id') and vals.get('category_id'):
            category = self.env['petty.cash.category'].browse(vals['category_id'])
            if category.expense_account_id:
                vals['account_id'] = category.expense_account_id.id
            else:
                raise ValidationError(
                    "Please set Expense Account on the selected Petty Cash Category."
                )
        return super().create(vals)

    @api.depends('discount', 'amount', 'tax_id')
    def _compute_amount(self):
        for line in self:
            amount_after_discount = line.amount * (1 - (line.discount / 100.0))
            if line.tax_id:
                tax_rate = line.tax_id.amount / 100.0
                line.amount_Tax = amount_after_discount * tax_rate
                line.amount_total = amount_after_discount + line.amount_Tax
            else:
                line.amount_Tax = 0.0
                line.amount_total = amount_after_discount





class PettyCashCategory(models.Model):
    _name = 'petty.cash.category'
    _description = 'Petty Cash Category'
    _rec_name = 'name'
    _order = 'name'

    company_id = fields.Many2one(
        comodel_name='res.company',
        string='company',
        required=False, change_default=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        related='company_id.currency_id',
        depends=['company_id.currency_id'],
        store=True, precompute=True)

    # tax_id = fields.Many2one('account.tax', string='Tax', required=True)

    name = fields.Char(string='Category Name', required=True, translate=True)
    complete_name = fields.Char(string='Complete Name', compute='_compute_complete_name', store=True)
    code = fields.Char(string='Category Code', required=True , related='expense_account_id.code')
    active = fields.Boolean(string='Active', default=True)
    parent_path = fields.Char(index=True)
    expense_account_id = fields.Many2one('account.account', string='Expense Account', required=True)
    account_tax_id = fields.Many2one(
        comodel_name='account.account',
        string="Account",
        store=True, readonly=False,
        domain="[('account_type', '=', 'asset_current'), ('company_id', '=', company_id)]",
        help="Vat Input Account",required=True
    )

    @api.depends('name', 'expense_account_id.name', 'expense_account_id.code')
    def _compute_complete_name(self):
        for category in self:
            if category.name:
                category.complete_name = '%s / %s / %s' % (
                    category.code or '',
                    category.expense_account_id.name or '',
                    category.name or ''
                )

            else:
                category.complete_name = category.name

    @api.constrains('name')
    def _check_name(self):
        for record in self:
            # Check if the name is empty
            if not record.name:
                raise ValidationError("Name cannot be empty.")

            # Check if the name is at least 3 characters long
            if len(record.name) < 3:
                raise ValidationError("Name must be at least 3 characters long.")

            # Check for duplicate names (ignoring the current record)
            duplicate = self.search([('name', '=', record.name), ('id', '!=', record.id)], limit=1)
            if duplicate:
                raise ValidationError(f"The name '{record.name}' is already taken.")

    @api.model
    def name_create(self, name):
        return self.create({'name': name}).name_get()[0]