from odoo import models, fields, api, _
from num2words import num2words
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tools.misc import formatLang


class PettyCashRequest(models.Model):
    _name = 'petty.cash.request'
    _description = 'Petty Cash Request'
    _order = 'date desc'  # Optional: To order requests by date
    _inherit = ['mail.thread', 'mail.activity.mixin']


    name = fields.Char("Request Code", readonly=True, default=lambda self: _('New'), copy=False)
    date = fields.Date(string="Request Date", default=fields.Date.today(), required=True)
    account_code = fields.Char(string="Account Code", compute="_compute_account_code", store=True)
    user_approval = fields.Many2one('res.users', string="User Approval", required=True)
    employee_petty = fields.Many2one(string="Employee Approval", related="petty_card.employee_id")
    petty_card = fields.Many2one('petty.cash.card', string="Petty Card", store=True)
    account_id = fields.Many2one(string="Account", related="petty_card.account_id",
        # required=True,
        )
    request_amount = fields.Float(string="Amount", required=True)
    amount_in_words = fields.Char(string="Amount in Words", compute="_compute_amount_in_words")
    petty_cash_account_id = fields.Many2one('petty.cash.account', string="Petty Cash Account")
    journal_id = fields.Many2one('account.journal', string="Journal")
    company_id = fields.Many2one('res.company', default=lambda self: self.env.user.company_id.id, string="Company")
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.ref('base.AED'))
    payment_type = fields.Selection([('send', 'Send'), ('receive', 'Receive')], default="receive",
                                    string="Payment Type", required=True)

    note = fields.Html(string="NOTES", store=True, readonly=False)
    follow = fields.Html(string="FOR THE FOLLOWING REASONS", store=True, readonly=False)
    purpose = fields.Text(string="Purpose")
    

    state = fields.Selection([
        ('draft', 'Draft'),
        ('approved', 'Confirmed'),
        ('paid', 'Paid'),
        ('reimbursed', 'Reimbursed')
    ], default='draft', string="Status", tracking=True)

    # @api.onchange('petty_code')
    # def _onchange_petty(self):
    #     self.write({
    #         'petty_card': self.env['petty.cash.card'].search([('name', '=', self.petty_code)], limit=1),
    #     })

    @api.depends('request_amount')
    def _compute_amount_in_words(self):
        for record in self:
            if record.request_amount:
                # Convert amount to words, specifying "dirham" and "fils"
                amount_in_words = num2words(record.request_amount, to='currency', lang='en')
                # Replace "euro" with "dirham" and "cents" with "fils"
                amount_in_words = amount_in_words.replace('euro', 'dirham').replace('cents', 'fils')
                # Capitalize the result and assign it
                record.amount_in_words = amount_in_words.capitalize()
            else:
                record.amount_in_words = ''

    @api.depends('account_id')
    def _compute_account_code(self):
        for rec in self:
            rec.account_code = rec.account_id.code if rec.account_id else ''

    def action_approve(self):
        self.state = 'approved'
        self.env['petty.cash.payment'].create({
            'user_approval': self.user_approval.id,
            'account_id': self.account_id.id,
            'amount': self.request_amount,
            'payment_type': self.payment_type,
            'employee_petty': self.employee_petty.id,
            'employee_request': self.id,
            'employee_card': self.petty_card.id,
        })
    #
    # def action_add_amount_to_model_b(self):
    #     if self.petty_card and self.request_amount >= 0:
    #         self.petty_card.add_amount(self.request_amount)
    #     else:
    #         raise UserError("Please change your amount.")

    def action_pay(self):
        self.state = 'paid'
        # self.action_add_amount_to_model_b()

    def action_reimburse(self):
        self.state = 'reimbursed'

    def action_to_draft(self):
        self.state = 'draft'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name'):
                existing_requests = self.search([('name', '=', vals.get('name'))])
                if existing_requests:
                    raise ValidationError(_("A Petty Cash Request with this Petty Code already exists."))
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('petty.cash.request') or _('New')
        return super(PettyCashRequest, self).create(vals_list)

    @api.model

    def get_dashboard_data(self, card_id=False, date_from=False, date_to=False):
        """Return KPI + ledger summaries for the OWL dashboard (Odoo 17).

        - KPIs are computed from *posted* account.move.line on petty-cash accounts
          (accounts linked to petty cash cards), not from operational payment records.
        - Optional filters:
            * card_id: show KPIs for one employee card only
            * date_from/date_to: restrict ledger movement (defaults to current month)
        """
        company = self.env.company
        currency = company.currency_id
        today = fields.Date.context_today(self)

        # Default period: current month to today
        month_start = today.replace(day=1)
        if date_from:
            try:
                date_from_val = fields.Date.to_date(date_from)
            except Exception:
                date_from_val = month_start
        else:
            date_from_val = month_start

        if date_to:
            try:
                date_to_val = fields.Date.to_date(date_to)
            except Exception:
                date_to_val = today
        else:
            date_to_val = today

        # Models
        Request = self.env['petty.cash.request'].sudo()
        Submission = self.env['petty.cash.submission'].sudo()
        Card = self.env['petty.cash.card'].sudo()
        MoveLine = self.env['account.move.line'].sudo()

        # Base domains (business objects)
        req_domain = [('company_id', '=', company.id)]
        sub_domain = [('company_id', '=', company.id)]

        pending_requests = Request.search_count(req_domain + [('state', '=', 'draft')])
        approved_requests = Request.search_count(req_domain + [('state', '=', 'approved')])
        paid_requests = Request.search_count(req_domain + [('state', '=', 'paid')])
        open_submissions = Submission.search_count(sub_domain + [('state', 'in', ('draft', 'submitted'))])

        # Cards for selector
        card_domain = [('company_id', '=', company.id)]
        if 'active' in Card._fields:
            card_domain.append(('active', '=', True))
        cards = Card.search(card_domain, order='employee_id, id')

        selected_card = None
        if card_id:
            selected_card = Card.browse(int(card_id)).exists()
            if selected_card and selected_card.company_id.id != company.id:
                selected_card = None

        def fmt(amount):
            return formatLang(self.env, amount or 0.0, currency_obj=currency)

        cards_payload = []
        for c in cards:
            emp = c.employee_id
            cards_payload.append({
                'id': c.id,
                'name': c.name,
                'employee_name': emp.name if emp else '',
                'employee_id': emp.id if emp else False,
                'account_id': c.account_id.id if c.account_id else False,
                'account_display': c.account_id.display_name if c.account_id else '',
                'balance': float(getattr(c.account_id, 'current_balance', 0.0) or 0.0),
                'balance_fmt': fmt(getattr(c.account_id, 'current_balance', 0.0) or 0.0),
            })

        # Petty cash accounts come from cards (or selected card)
        if selected_card and selected_card.account_id:
            petty_accounts = [selected_card.account_id.id]
        else:
            petty_accounts = cards.mapped('account_id').ids

        # If no accounts, return empty dashboard but with selectors
        if not petty_accounts:
            return {
                'filters': {
                    'card_id': selected_card.id if selected_card else False,
                    'date_from': fields.Date.to_string(date_from_val),
                    'date_to': fields.Date.to_string(date_to_val),
                },
                'cards': cards_payload,
                'selected': None,
                'kpis': {
                    'balance': fmt(0.0),
                    'debit_period': fmt(0.0),
                    'credit_period': fmt(0.0),
                    'net_period': fmt(0.0),
                    'pending_requests': pending_requests,
                    'approved_requests': approved_requests,
                    'paid_requests': paid_requests,
                    'open_submissions': open_submissions,
                },
                'transactions': [],
                'top_in_accounts': [],
                'top_out_accounts': [],
                'company_id': company.id,
                'currency_id': currency.id,
            }

        posted_domain_base = [
            ('company_id', '=', company.id),
            ('account_id', 'in', petty_accounts),
            ('parent_state', '=', 'posted'),
        ]

        # Current balance (all time) on selected petty accounts
        all_lines = MoveLine.search(posted_domain_base)
        balance_amt = sum(all_lines.mapped('debit')) - sum(all_lines.mapped('credit'))

        # Period movement
        period_lines = MoveLine.search(posted_domain_base + [
            ('date', '>=', date_from_val),
            ('date', '<=', date_to_val),
        ])
        debit_period = sum(period_lines.mapped('debit'))
        credit_period = sum(period_lines.mapped('credit'))
        net_period = debit_period - credit_period

        # Latest requests (table)
        latest = Request.search(req_domain, order='date desc, id desc', limit=10)
        state_map = dict(Request._fields['state'].selection)
        transactions = [{
            'id': r.id,
            'name': getattr(r, 'request_code', False) or r.name,
            'date': fields.Date.to_string(getattr(r, 'date', False) or r.create_date.date()),
            'amount': fmt(getattr(r, 'request_amount', 0.0) or 0.0),
            'state': state_map.get(r.state, r.state),
        } for r in latest]

        # Counterpart aggregation for the selected period
        move_ids_in = period_lines.filtered(lambda l: l.debit > 0).mapped('move_id').ids
        move_ids_out = period_lines.filtered(lambda l: l.credit > 0).mapped('move_id').ids

        def agg_counterparts(move_ids, sum_field):
            if not move_ids:
                return []
            lines = MoveLine.search([
                ('move_id', 'in', move_ids),
                ('parent_state', '=', 'posted'),
                ('company_id', '=', company.id),
                ('account_id', 'not in', petty_accounts),
            ])
            buckets = {}
            for ln in lines:
                amt = getattr(ln, sum_field) or 0.0
                if not amt:
                    continue
                acc = ln.account_id
                if acc.id not in buckets:
                    buckets[acc.id] = {
                        'id': acc.id,
                        'code': acc.code or '',
                        'name': acc.name or '',
                        'display_name': acc.display_name or '',
                        'amount': 0.0,
                        'amount_fmt': None,
                    }
                buckets[acc.id]['amount'] += amt
            items = list(buckets.values())
            items.sort(key=lambda x: x['amount'], reverse=True)
            for it in items:
                it['amount_fmt'] = fmt(it['amount'])
            return items[:6]

        top_in_accounts = agg_counterparts(move_ids_in, 'credit')   # counterpart credited
        top_out_accounts = agg_counterparts(move_ids_out, 'debit')  # counterpart debited

        selected_payload = None
        if selected_card:
            emp = selected_card.employee_id
            selected_payload = {
                'card_id': selected_card.id,
                'card_name': selected_card.name,
                'employee_name': emp.name if emp else '',
                'employee_id': emp.id if emp else False,
                'department': getattr(emp.department_id, 'name', '') if emp else '',
                'job': getattr(emp.job_id, 'name', '') if emp else '',
                'account_display': selected_card.account_id.display_name if selected_card.account_id else '',
                'balance_fmt': fmt(getattr(selected_card.account_id, 'current_balance', 0.0) or 0.0),
            }

        return {
            'filters': {
                'card_id': selected_card.id if selected_card else False,
                'date_from': fields.Date.to_string(date_from_val),
                'date_to': fields.Date.to_string(date_to_val),
            },
            'cards': cards_payload,
            'selected': selected_payload,
            'kpis': {
                'balance': fmt(balance_amt),
                'debit_period': fmt(debit_period),
                'credit_period': fmt(credit_period),
                'net_period': fmt(net_period),
                'pending_requests': pending_requests,
                'approved_requests': approved_requests,
                'paid_requests': paid_requests,
                'open_submissions': open_submissions,
            },
            'transactions': transactions,
            'top_in_accounts': top_in_accounts,
            'top_out_accounts': top_out_accounts,
            'company_id': company.id,
            'currency_id': currency.id,
            'period_start': fields.Date.to_string(date_from_val),
            'period_end': fields.Date.to_string(date_to_val),
            'petty_account_ids': petty_accounts,
        }

    def unlink(self):
        for record in self:
            if record.state == 'paid':
                raise UserError(_("You cannot delete a Petty Cash Request that is already paid."))
        return super(PettyCashRequest, self).unlink()
