from datetime import date
import calendar
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero


class AccountFiscalYearPeriod(models.Model):
    _name = 'account.fiscal.year.period'
    _description = 'Controlled Fiscal Year Period'
    _inherit = ['mail.thread']
    _order = 'date_from desc, id desc'

    name = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, tracking=True)
    date_from = fields.Date(required=True, tracking=True)
    date_to = fields.Date(required=True, tracking=True)
    closing_id = fields.Many2one('account.fiscal.year.closing', compute='_compute_closing', store=True)
    closing_state = fields.Selection(related='closing_id.state', string='Closing Status', store=True, readonly=True)
    is_closed = fields.Boolean(compute='_compute_status', store=True)
    can_be_closed = fields.Boolean(compute='_compute_status', store=True)
    previous_period_id = fields.Many2one('account.fiscal.year.period', compute='_compute_previous_period', store=True)
    note = fields.Text(readonly=True)
    posted_move_count = fields.Integer(string='Posted Entries', compute='_compute_entry_counts', search='_search_posted_move_count')
    has_posted_entries = fields.Boolean(string='Has Posted Entries', compute='_compute_entry_counts', search='_search_has_posted_entries')

    _sql_constraints = [
        ('uniq_company_period_dates', 'unique(company_id, date_from, date_to)', 'This fiscal year period already exists for this company.'),
        ('uniq_company_period_name', 'unique(company_id, name)', 'This fiscal year name already exists for this company.'),
    ]

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for rec in self:
            if rec.date_from > rec.date_to:
                raise ValidationError(_('Date From must be before Date To.'))
            overlap = self.search([
                ('id', '!=', rec.id),
                ('company_id', '=', rec.company_id.id),
                ('date_from', '<=', rec.date_to),
                ('date_to', '>=', rec.date_from),
            ], limit=1)
            if overlap:
                raise ValidationError(_('Fiscal year periods cannot overlap. Overlapping period: %s') % overlap.display_name)

    @api.depends('company_id', 'date_from')
    def _compute_previous_period(self):
        for rec in self:
            previous = self.search([
                ('company_id', '=', rec.company_id.id),
                ('date_to', '<', rec.date_from),
            ], order='date_to desc', limit=1)
            rec.previous_period_id = previous.id

    @api.depends('company_id', 'date_from', 'date_to')
    def _compute_closing(self):
        Closing = self.env['account.fiscal.year.closing']
        for rec in self:
            closing = Closing.search([
                ('company_id', '=', rec.company_id.id),
                ('fiscal_year_id', '=', rec.id),
                ('state', '!=', 'cancelled'),
            ], order='id desc', limit=1)
            rec.closing_id = closing.id

    @api.depends(
        'closing_state',
        'previous_period_id.closing_state',
        'previous_period_id.has_posted_entries'
    )
    def _compute_status(self):
        closed_states = ('closed', 'locked', 'reclosed')

        for rec in self:
            rec.is_closed = rec.closing_state in closed_states

            # No previous year
            if not rec.previous_period_id:
                rec.can_be_closed = True
                continue

            # Previous year exists but has no entries
            if not rec.previous_period_id.has_posted_entries:
                rec.can_be_closed = True
                continue

            # Previous year must be closed
            rec.can_be_closed = (
                    rec.previous_period_id.closing_state in closed_states
            )

    def _get_periods_with_posted_entries(self, operator=None, value=None):
        companies = self.env.companies.ids or [self.env.company.id]
        self.env.cr.execute("""
            SELECT DISTINCT p.id
              FROM account_fiscal_year_period p
              JOIN account_move_line aml ON aml.company_id = p.company_id
              JOIN account_move am ON am.id = aml.move_id
             WHERE p.company_id = ANY(%s)
               AND am.state = 'posted'
               AND aml.date >= p.date_from
               AND aml.date <= p.date_to
        """, (companies,))
        return [r[0] for r in self.env.cr.fetchall()]

    def _search_has_posted_entries(self, operator, value):
        ids = self._get_periods_with_posted_entries()
        positive = (operator in ('=', '==') and bool(value)) or (operator in ('!=', '<>') and not bool(value))
        return [('id', 'in' if positive else 'not in', ids or [0])]

    def _search_posted_move_count(self, operator, value):
        ids = self._get_periods_with_posted_entries()
        if operator in ('>', '>=') and float(value or 0) <= 0:
            return [('id', 'in', ids or [0])]
        if operator in ('=', '==') and float(value or 0) == 0:
            return [('id', 'not in', ids or [0])]
        if operator in ('!=', '<>') and float(value or 0) == 0:
            return [('id', 'in', ids or [0])]
        return []

    def _compute_entry_counts(self):
        for rec in self:
            domain = [
                ('company_id', '=', rec.company_id.id),
                ('date', '>=', rec.date_from),
                ('date', '<=', rec.date_to),
                ('state', '=', 'posted'),

                # Ignore technical/opening journals
                ('journal_id.code', 'not in', [
                    'OPJ',
                    'MISC',
                    'CLS',
                    'CLO',
                    'OPEN',
                ]),
            ]

            count = self.env['account.move'].sudo().search_count(domain) \
                if rec.company_id and rec.date_from and rec.date_to else 0

            rec.posted_move_count = count
            rec.has_posted_entries = bool(count)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('allow_fiscal_year_closing_system'):
            raise UserError(_('Fiscal year periods are generated automatically from company fiscal year settings and posted accounting entries. Manual creation is not allowed.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('allow_fiscal_year_closing_system'):
            protected = {'name', 'company_id', 'date_from', 'date_to'} & set(vals)
            if protected:
                raise UserError(_('Fiscal year periods are controlled by the fiscal closing engine and cannot be manually edited.'))
        return super().write(vals)

    def unlink(self):
        if self.env.context.get('module_uninstall'):
            return super().unlink()
        raise UserError(_('Fiscal year periods cannot be deleted. They are part of the fiscal audit trail. Empty periods are hidden from closing selection instead.'))

    @api.model
    def _period_dates_for_year(self, company, fiscal_year_label):
        year = int(fiscal_year_label)
        month = int(company.fiscal_year_start_month or '1')
        day = company.fiscal_year_start_day or 1
        last_day = calendar.monthrange(year, month)[1]
        day = min(max(day, 1), last_day)
        start = date(year, month, day)
        end = start + relativedelta(years=1, days=-1)
        return start, end

    @api.model
    def generate_missing_periods(self, company=None, years_back=5, years_forward=1):
        companies = company or self.env.companies
        today = fields.Date.context_today(self)
        for comp in companies:
            start_year = today.year - years_back
            end_year = today.year + years_forward
            for year in range(start_year, end_year + 1):
                date_from, date_to = self._period_dates_for_year(comp, str(year))
                if not self.search([('company_id', '=', comp.id), ('date_from', '=', date_from), ('date_to', '=', date_to)], limit=1):
                    self.sudo().with_context(allow_fiscal_year_closing_system=True).create({
                        'name': str(year),
                        'company_id': comp.id,
                        'date_from': date_from,
                        'date_to': date_to,
                    })
        return True

    def action_create_closing(self):
        self.ensure_one()
        closed_states = ('closed', 'locked', 'reclosed')

        previous = self.previous_period_id

        if previous and previous.has_posted_entries:
            if previous.closing_state not in closed_states:
                raise UserError(
                    _('You cannot close %s before closing previous fiscal year %s.')
                    % (self.fiscal_year, previous.display_name)
                )
        if not self.has_posted_entries:
            raise UserError(_('This fiscal year has no posted accounting entries, so it is hidden/protected from closing. Select a fiscal year that contains posted entries.'))
        if self.closing_id and self.closing_state != 'cancelled':
            return {
                'name': _('Fiscal Year Closing'),
                'type': 'ir.actions.act_window',
                'res_model': 'account.fiscal.year.closing',
                'res_id': self.closing_id.id,
                'view_mode': 'form',
                'target': 'current',
            }
        company = self.company_id
        if not company.year_close_journal_id or not company.retained_earnings_account_id:
            raise UserError(_('Configure Closing Journal and Retained Earnings Account first.'))
        closing = self.env['account.fiscal.year.closing'].sudo().with_context(allow_fiscal_year_closing_system=True).create({
            'company_id': company.id,
            'fiscal_year_id': self.id,
            'closing_date': self.date_to + relativedelta(days=1),
            'journal_id': company.year_close_journal_id.id,
            'retained_earnings_account_id': company.retained_earnings_account_id.id,
            'auto_lock_after_post': company.auto_lock_after_post,
            'immutable_posted': company.enforce_immutable_posted,
            'reopen_method': company.reopen_method,
            'reopen_adjustment_account_id': company.fiscal_reopen_adjustment_account_id.id,
        })
        return {
            'name': _('Fiscal Year Closing'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.fiscal.year.closing',
            'res_id': closing.id,
            'view_mode': 'form',
            'target': 'current',
        }


class AccountFiscalYearClosing(models.Model):
    _name = 'account.fiscal.year.closing'
    _description = 'Fiscal Year Closing'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_to desc, id desc'

    name = fields.Char(default='New', copy=False, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, tracking=True)
    fiscal_year_id = fields.Many2one(
        'account.fiscal.year.period', required=True, tracking=True,
        domain="[('company_id', '=', company_id), ('is_closed', '=', False), ('can_be_closed', '=', True), ('has_posted_entries', '=', True)]",
        help='Controlled fiscal year. Dates are read from this record to avoid random/manual period input.',
    )
    fiscal_year = fields.Char(related='fiscal_year_id.name', store=True, readonly=True)
    date_from = fields.Date(related='fiscal_year_id.date_from', store=True, readonly=True)
    date_to = fields.Date(related='fiscal_year_id.date_to', store=True, readonly=True)
    closing_date = fields.Date(required=True, tracking=True, help='Accounting date used for the closing entry. Usually the fiscal year last day.')
    journal_id = fields.Many2one('account.journal', required=True, domain="[('type','=','general'), ('company_id','=',company_id)]", tracking=True)
    retained_earnings_account_id = fields.Many2one('account.account', required=True, domain="[('deprecated','=',False), ('company_id','=',company_id)]", tracking=True)
    reopen_method = fields.Selection([
        ('reversal', 'Reverse Original Closing Entry'),
        ('adjustment_account', 'Use Fiscal Reopen Settlement Account'),
    ], default=lambda self: self.env.company.reopen_method or 'reversal', required=True, tracking=True)
    reopen_adjustment_account_id = fields.Many2one(
        'account.account', string='Fiscal Reopen Settlement Account',
        domain="[('deprecated','=',False), ('company_id','=',company_id)]",
        tracking=True,
    )
    move_id = fields.Many2one('account.move', readonly=True, copy=False, tracking=True)
    reversal_move_id = fields.Many2one('account.move', string='Reopen Entry', readonly=True, copy=False, tracking=True)
    previous_closing_id = fields.Many2one('account.fiscal.year.closing', readonly=True, copy=False)
    reclose_count = fields.Integer(default=0, readonly=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('generated', 'Generated'),
        ('closed', 'Closed'),
        ('reopened', 'Reopened'),
        ('reclosed', 'Reclosed'),
        ('locked', 'Locked'),
        ('cancelled', 'Cancelled'),
    ], default='draft', tracking=True)
    total_income = fields.Monetary(readonly=True, currency_field='currency_id')
    total_expense = fields.Monetary(readonly=True, currency_field='currency_id')
    net_result = fields.Monetary(readonly=True, currency_field='currency_id', help='Debit-positive balance of P&L accounts. Negative means net profit, positive means net loss.')
    currency_id = fields.Many2one(related='company_id.currency_id', readonly=True)
    line_ids = fields.One2many('account.fiscal.year.closing.line', 'closing_id', readonly=True, copy=False)
    audit_ids = fields.One2many('account.fiscal.year.closing.audit', 'closing_id', readonly=True, copy=False)
    auto_lock_after_post = fields.Boolean(default=lambda self: self.env.company.auto_lock_after_post)
    reopen_reason = fields.Text(readonly=True, copy=False)
    immutable_posted = fields.Boolean(default=lambda self: self.env.company.enforce_immutable_posted, help='When enabled, posted entries inside this fiscal year are protected while this closing is closed/locked/reclosed.')
    previous_lock_date = fields.Date(readonly=True, copy=False)
    checklist_checked = fields.Boolean(readonly=True, copy=False)
    checklist_note = fields.Text(readonly=True, copy=False)
    draft_move_count = fields.Integer(readonly=True, copy=False)
    draft_invoice_count = fields.Integer(readonly=True, copy=False)
    posted_move_count = fields.Integer(readonly=True, copy=False)
    adjustment_move_count = fields.Integer(readonly=True, copy=False, help='Posted non-closing entries dated in this fiscal year and created after the last reopen.')
    previous_net_result = fields.Monetary(readonly=True, currency_field='currency_id', copy=False)
    net_result_difference = fields.Monetary(readonly=True, currency_field='currency_id', copy=False)

    _sql_constraints = [
        ('uniq_company_fiscal_period_active', 'unique(company_id, fiscal_year_id, state)', 'A closing with the same company, fiscal year and state already exists.'),
    ]

    @api.onchange('company_id')
    def _onchange_company_id(self):
        for rec in self:
            company = rec.company_id
            rec.journal_id = company.year_close_journal_id
            rec.retained_earnings_account_id = company.retained_earnings_account_id
            rec.reopen_method = company.reopen_method
            rec.reopen_adjustment_account_id = company.fiscal_reopen_adjustment_account_id
            rec.auto_lock_after_post = company.auto_lock_after_post
            rec.immutable_posted = company.enforce_immutable_posted

    @api.onchange('fiscal_year_id')
    def _onchange_fiscal_year_id(self):
        for rec in self:
            if rec.fiscal_year_id:
                rec.closing_date = rec.fiscal_year_id.date_to + relativedelta(days=1)

    @api.constrains('fiscal_year_id')
    def _check_previous_year_closed(self):
        for rec in self:
            closed_states = ('closed', 'locked', 'reclosed')

            if rec.fiscal_year_id and rec.fiscal_year_id.previous_period_id:
                prev = rec.fiscal_year_id.previous_period_id

                if prev.has_posted_entries and prev.closing_state not in closed_states:
                    raise ValidationError(
                        _('Previous fiscal year must be closed before closing %s.')
                        % rec.fiscal_year_id.display_name
                    )

    @api.constrains('date_from', 'date_to', 'closing_date')
    def _check_dates(self):
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_from > rec.date_to:
                raise ValidationError(_('Date From must be before Date To.'))
            if rec.closing_date and rec.date_to:
                allowed_closing_date = rec.date_to + relativedelta(days=1)
                if rec.closing_date != allowed_closing_date:
                    raise ValidationError(
                        _('Closing Date must be the first day after the fiscal year end: %s')
                        % allowed_closing_date
                    )

    @api.constrains('reopen_method', 'reopen_adjustment_account_id')
    def _check_reopen_account(self):
        for rec in self:
            if rec.reopen_method == 'adjustment_account' and not rec.reopen_adjustment_account_id:
                raise ValidationError(_('Fiscal Reopen Settlement Account is required when reopen method is adjustment account.'))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('allow_fiscal_year_closing_system'):
            raise UserError(_('Fiscal closing records cannot be created manually. Use Fiscal Years to Close and the controlled workflow buttons.'))
        Period = self.env['account.fiscal.year.period']
        seq = self.env['ir.sequence']
        for vals in vals_list:
            if not vals.get('fiscal_year_id') and vals.get('fiscal_year') and vals.get('company_id'):
                period = Period.search([('company_id', '=', vals['company_id']), ('name', '=', vals['fiscal_year'])], limit=1)
                if period:
                    vals['fiscal_year_id'] = period.id
            if vals.get('fiscal_year_id') and not vals.get('closing_date'):
                period = Period.browse(vals['fiscal_year_id'])
                vals['closing_date'] = period.date_to + relativedelta(days=1)
            if vals.get('name', 'New') == 'New':
                vals['name'] = seq.next_by_code('account.fiscal.year.closing') or 'New'
        records = super().create(vals_list)
        for rec in records:
            rec._log_audit('create', _('Fiscal year closing record created.'))
            if rec.fiscal_year_id:
                rec.fiscal_year_id._compute_closing()
                rec.fiscal_year_id._compute_status()
                next_period = self.env['account.fiscal.year.period'].search([('company_id', '=', rec.company_id.id), ('date_from', '>', rec.fiscal_year_id.date_to)], order='date_from asc', limit=1)
                if next_period:
                    next_period._compute_previous_period()
                    next_period._compute_status()
        return records


    def write(self, vals):
        if vals and not self.env.context.get('allow_fiscal_year_closing_system'):
            locked_setup_fields = {
                'company_id', 'fiscal_year_id', 'journal_id',
                'retained_earnings_account_id', 'reopen_method', 'reopen_adjustment_account_id',
                'auto_lock_after_post', 'immutable_posted', 'previous_closing_id', 'reclose_count',
            }
            if locked_setup_fields & set(vals):
                raise UserError(_('Fiscal closing records are system-controlled. Configure the company settings first, then use the Fiscal Years to Close workflow. Manual editing of closing setup fields is not allowed.'))
        res = super().write(vals)
        if {'state', 'fiscal_year_id'} & set(vals):
            for rec in self:
                if rec.fiscal_year_id:
                    rec.fiscal_year_id._compute_closing()
                    rec.fiscal_year_id._compute_status()
                    next_period = self.env['account.fiscal.year.period'].search([('company_id', '=', rec.company_id.id), ('date_from', '>', rec.fiscal_year_id.date_to)], order='date_from asc', limit=1)
                    if next_period:
                        next_period._compute_previous_period()
                        next_period._compute_status()
        return res

    def _log_audit(self, action, note=None, move_id=False):
        self.env['account.fiscal.year.closing.audit'].sudo().create({
            'closing_id': self.id,
            'action': action,
            'user_id': self.env.user.id,
            'note': note,
            'move_id': move_id or False,
            'state': self.state,
        })

    def _ensure_manager(self):
        if not self.env.user.has_group('account_fiscal_year_closing.group_fiscal_year_closing_manager'):
            raise UserError(_('Only Fiscal Year Closing Managers can perform this action.'))

    def _get_pl_account_domain(self):
        return [
            ('company_id', '=', self.company_id.id),
            ('deprecated', '=', False),
            '|', ('account_type', '=like', 'income%'), ('account_type', '=like', 'expense%'),
        ]

    def _compute_account_balance(self, account):
        self.env.cr.execute('''
            SELECT COALESCE(SUM(aml.debit), 0.0), COALESCE(SUM(aml.credit), 0.0), COALESCE(SUM(aml.balance), 0.0)
              FROM account_move_line aml
              JOIN account_move am ON am.id = aml.move_id
             WHERE aml.company_id = %s
               AND aml.account_id = %s
               AND am.state = 'posted'
               AND aml.date >= %s
               AND aml.date <= %s
        ''', (self.company_id.id, account.id, self.date_from, self.date_to))
        return self.env.cr.fetchone()

    def _check_no_previous_open_year(self):
        for rec in self:

            prev = rec.fiscal_year_id.previous_period_id

            if not prev:
                continue

            # Ignore empty fiscal years
            if not prev.has_posted_entries:
                continue

            if prev.closing_state not in ('closed', 'locked', 'reclosed'):
                raise UserError(
                    _('You cannot close %s before closing previous fiscal year %s.')
                    % (rec.fiscal_year, prev.display_name)
                )


    def _run_pre_closing_checks(self, raise_error=False):
        self.ensure_one()
        Move = self.env['account.move'].sudo().with_context(active_test=False)
        common_domain = [
            ('company_id', '=', self.company_id.id),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]
        draft_moves = Move.search_count(common_domain + [('state', '=', 'draft'), ('move_type', '=', 'entry')])
        draft_invoices = Move.search_count(common_domain + [('state', '=', 'draft'), ('move_type', '!=', 'entry')])
        posted_moves = Move.search_count(common_domain + [('state', '=', 'posted')])
        messages = []
        if draft_moves:
            messages.append(_('%s draft journal entries still exist inside this fiscal year.') % draft_moves)
        if draft_invoices:
            messages.append(_('%s draft invoices/bills/refunds still exist inside this fiscal year.') % draft_invoices)
        if not self.journal_id or self.journal_id.type != 'general':
            messages.append(_('Closing journal must be a General journal.'))
        if not self.retained_earnings_account_id:
            messages.append(_('Retained Earnings account is not configured.'))
        elif not (self.retained_earnings_account_id.account_type or '').startswith('equity'):
            messages.append(_('Retained Earnings account should be an Equity account.'))
        if self.reopen_method == 'adjustment_account' and not self.reopen_adjustment_account_id:
            messages.append(_('Fiscal Reopen Settlement Account is required for the selected reopen method.'))
        if self.company_id.fiscalyear_lock_date and self.company_id.fiscalyear_lock_date >= self.closing_date:
            messages.append(_('Current Fiscal Year Lock Date may prevent generating/posting the closing entry unless the workflow context is used.'))
        ok = not messages
        note = ok and _('Pre-closing check passed.') or '\n'.join(messages)
        self.write({
            'checklist_checked': True,
            'checklist_note': note,
            'draft_move_count': draft_moves,
            'draft_invoice_count': draft_invoices,
            'posted_move_count': posted_moves,
        })
        self._log_audit('check', note)
        if raise_error and not ok:
            raise UserError(_('Pre-closing checks failed:\n%s') % note)
        return ok

    def action_check_before_closing(self):
        for rec in self:
            rec._ensure_manager()
            rec._run_pre_closing_checks(raise_error=False)
        return True

    def action_generate_closing_entry(self):
        """Generate the year-end closing entry.

        Important custom behavior:
        - First close: create the closing journal entry.
        - Reopened year: update the SAME closing journal entry instead of creating
          a reversal or a new closing cycle.
        """
        for rec in self:
            rec._ensure_manager()
            rec._check_no_previous_open_year()
            rec._run_pre_closing_checks(raise_error=True)

            if rec.state not in ('draft', 'reopened'):
                raise UserError(_('Closing entry can be generated only from Draft or Reopened state.'))

            if rec.move_id and rec.move_id.state == 'posted' and rec.state != 'reopened':
                raise UserError(_('A posted closing entry already exists.'))

            existing = self.search([
                ('id', '!=', rec.id),
                ('company_id', '=', rec.company_id.id),
                ('fiscal_year_id', '=', rec.fiscal_year_id.id),
                ('state', 'in', ['generated', 'closed', 'locked', 'reclosed']),
            ], limit=1)
            if existing and rec.state != 'reopened':
                raise UserError(_('Another active closing already exists for this fiscal year: %s') % existing.display_name)

            # If the year was locked, move the lock date back before editing the
            # original closing move.
            if rec.state == 'reopened':
                rec._unlock_if_needed()

            rec.line_ids.sudo().with_context(allow_fiscal_year_closing_system=True).unlink()

            move_lines = []
            total_balance = 0.0
            total_income = 0.0
            total_expense = 0.0

            accounts = self.env['account.account'].search(rec._get_pl_account_domain(), order='code')
            for account in accounts:
                debit, credit, balance = rec._compute_account_balance(account)
                if float_is_zero(balance, precision_rounding=rec.currency_id.rounding):
                    continue

                total_balance += balance
                if (account.account_type or '').startswith('income'):
                    total_income += balance
                else:
                    total_expense += balance

                close_debit = balance < 0 and abs(balance) or 0.0
                close_credit = balance > 0 and balance or 0.0

                move_lines.append((0, 0, {
                    'account_id': account.id,
                    'name': _('Close %s - %s') % (rec.fiscal_year, account.display_name),
                    'debit': close_debit,
                    'credit': close_credit,
                }))

                rec.env['account.fiscal.year.closing.line'].sudo().with_context(
                    allow_fiscal_year_closing_system=True
                ).create({
                    'closing_id': rec.id,
                    'account_id': account.id,
                    'debit': debit,
                    'credit': credit,
                    'balance': balance,
                    'closing_debit': close_debit,
                    'closing_credit': close_credit,
                })

            if not move_lines:
                raise UserError(_('No income/expense balances were found to close.'))

            retained_debit = total_balance > 0 and total_balance or 0.0
            retained_credit = total_balance < 0 and abs(total_balance) or 0.0
            move_lines.append((0, 0, {
                'account_id': rec.retained_earnings_account_id.id,
                'name': _('Transfer net result to Retained Earnings - %s') % rec.fiscal_year,
                'debit': retained_debit,
                'credit': retained_credit,
            }))

            move_vals = {
                'move_type': 'entry',
                'date': rec.closing_date,
                'journal_id': rec.journal_id.id,
                'company_id': rec.company_id.id,
                'ref': _('YEAR END CLOSING %s') % rec.fiscal_year,
                'is_fiscal_year_closing': True,
                'fiscal_year_closing_id': rec.id,
                'line_ids': move_lines,
            }

            if rec.move_id:
                move = rec.move_id.sudo().with_context(allow_fiscal_year_closing_update=True)
                if move.state == 'posted':
                    move.button_draft()
                move.line_ids.with_context(allow_fiscal_year_closing_update=True).unlink()
                move.write(move_vals)
                log_message = _('Existing closing journal entry updated.')
            else:
                move = self.env['account.move'].sudo().with_context(
                    allow_fiscal_year_closing_update=True
                ).create(move_vals)
                log_message = _('Closing journal entry generated.')

            rec.with_context(allow_fiscal_year_closing_system=True).write({
                'move_id': move.id,
                'state': 'generated',
                'total_income': total_income,
                'total_expense': total_expense,
                'net_result': total_balance,
                'net_result_difference': total_balance - rec.previous_net_result,
            })
            rec._log_audit('generate', log_message, move.id)
        return True

    def action_post_closing_entry(self):
        for rec in self:
            rec._ensure_manager()
            rec._check_no_previous_open_year()
            if not rec.move_id:
                raise UserError(_('Generate the closing entry first.'))
            if rec.move_id.state != 'posted':
                rec.move_id.with_context(allow_fiscal_year_closing_update=True).action_post()
            new_state = 'reclosed' if rec.previous_closing_id or rec.reclose_count else 'closed'
            rec.write({'state': new_state})
            rec._log_audit('post', _('Closing journal entry posted.'), rec.move_id.id)
            if rec.auto_lock_after_post:
                rec.action_lock_fiscal_year()
        return True

    def action_lock_fiscal_year(self):
        for rec in self:
            rec._ensure_manager()
            if rec.state not in ('closed', 'reclosed'):
                raise UserError(_('Only closed/reclosed fiscal years can be locked.'))
            old_lock = rec.company_id.fiscalyear_lock_date
            rec.company_id.sudo().write({'fiscalyear_lock_date': rec.date_to})
            rec.write({'state': 'locked', 'previous_lock_date': old_lock})
            rec._log_audit('lock', _('Fiscal year lock date set to %s. Previous lock date: %s') % (rec.date_to, old_lock or '-'))
        return True

    def action_open_reopen_wizard(self):
        self.ensure_one()
        self._ensure_manager()
        return {
            'name': _('Reopen Fiscal Year'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.fiscal.year.reopen.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_closing_id': self.id,
            },
        }

    def _unlock_if_needed(self):
        self.ensure_one()
        if self.company_id.fiscalyear_lock_date and self.company_id.fiscalyear_lock_date >= self.date_to:
            old_lock = self.company_id.fiscalyear_lock_date
            new_lock = self.date_from - relativedelta(days=1)
            self.company_id.sudo().write({'fiscalyear_lock_date': new_lock})
            self.write({'previous_lock_date': old_lock})
            self._log_audit('unlock', _('Fiscal year lock date moved from %s to %s for controlled reopening.') % (old_lock, new_lock))

    def _create_reversal_move(self, reason):
        self.ensure_one()
        if not self.move_id or self.move_id.state != 'posted':
            raise UserError(_('Only a posted closing entry can be reopened.'))
        self._unlock_if_needed()
        line_vals = []
        for line in self.move_id.line_ids:
            line_vals.append((0, 0, {
                'account_id': line.account_id.id,
                'partner_id': line.partner_id.id or False,
                'name': _('Reversal of %s') % (line.name or self.move_id.name),
                'debit': line.credit,
                'credit': line.debit,
            }))
        reversal = self.env['account.move'].sudo().with_context(allow_fiscal_year_closing_update=True).create({
            'move_type': 'entry',
            'date': self.date_to,
            'journal_id': self.journal_id.id,
            'company_id': self.company_id.id,
            'ref': _('REVERSAL YEAR END CLOSING %s - %s') % (self.fiscal_year, self.name),
            'line_ids': line_vals,
        })
        reversal.action_post()
        return reversal

    def _create_adjustment_reopen_move(self, adjustment_account, reason):
        self.ensure_one()
        if not adjustment_account:
            raise UserError(_('Fiscal Reopen Settlement Account is required.'))
        if adjustment_account.company_id != self.company_id:
            raise UserError(_('Settlement account must belong to the same company.'))
        if adjustment_account == self.retained_earnings_account_id:
            raise UserError(_('Settlement account cannot be the same as Retained Earnings account.'))
        if not self.move_id or self.move_id.state != 'posted':
            raise UserError(_('Only a posted closing entry can be reopened.'))
        self._unlock_if_needed()

        retained_debit = retained_credit = 0.0
        for line in self.move_id.line_ids:
            if line.account_id == self.retained_earnings_account_id:
                retained_debit += line.debit
                retained_credit += line.credit
        if float_is_zero(retained_debit - retained_credit, precision_rounding=self.currency_id.rounding):
            raise UserError(_('Could not find a Retained Earnings amount on the original closing entry. Use reversal method.'))

        line_vals = []
        # Settlement reopening affects only Retained Earnings and the selected settlement account.
        # It does NOT restore every P&L account, by design.
        if retained_credit > retained_debit:
            amt = retained_credit - retained_debit
            line_vals = [
                (0, 0, {'account_id': self.retained_earnings_account_id.id, 'name': _('Reopen retained earnings settlement %s') % self.fiscal_year, 'debit': amt, 'credit': 0.0}),
                (0, 0, {'account_id': adjustment_account.id, 'name': _('Fiscal reopen settlement %s') % self.fiscal_year, 'debit': 0.0, 'credit': amt}),
            ]
        else:
            amt = retained_debit - retained_credit
            line_vals = [
                (0, 0, {'account_id': adjustment_account.id, 'name': _('Fiscal reopen settlement %s') % self.fiscal_year, 'debit': amt, 'credit': 0.0}),
                (0, 0, {'account_id': self.retained_earnings_account_id.id, 'name': _('Reopen retained earnings settlement %s') % self.fiscal_year, 'debit': 0.0, 'credit': amt}),
            ]
        move = self.env['account.move'].sudo().with_context(allow_fiscal_year_closing_update=True).create({
            'move_type': 'entry',
            'date': self.date_to,
            'journal_id': self.journal_id.id,
            'company_id': self.company_id.id,
            'ref': _('FISCAL REOPEN SETTLEMENT %s - %s') % (self.fiscal_year, self.name),
            'line_ids': line_vals,
        })
        move.with_context(allow_fiscal_year_closing_update=True).action_post()
        return move

    def action_reopen(self, reason, reopen_method=False, adjustment_account=False):
        """Reopen the fiscal year without creating any accounting entry.

        The original closing journal is kept and will be updated in-place when
        the user re-generates / re-closes the year.
        """
        for rec in self:
            rec._ensure_manager()
            if rec.state not in ('closed', 'locked', 'reclosed'):
                raise UserError(_('Only closed/locked/reclosed fiscal years can be reopened.'))

            rec._unlock_if_needed()
            rec.with_context(allow_fiscal_year_closing_system=True).write({
                'state': 'reopened',
                'reopen_reason': reason,
                # Keep the field value for configuration/history, but no
                # reversal/adjustment journal is created.
                'reopen_method': reopen_method or rec.reopen_method or 'reversal',
                'reversal_move_id': False,
            })
            rec._log_audit('reopen', _(
                'Fiscal year reopened without creating reversal or adjustment journal.\nReason: %s'
            ) % (reason or '-'))
        return True

    def action_reclose(self):
        """Update and post the same closing journal after a reopened year.

        No copy record, no reversal journal, no new closing journal.
        """
        self.ensure_one()
        self._ensure_manager()
        if self.state != 'reopened':
            raise UserError(_('Only reopened fiscal years can be reclosed.'))

        previous_result = self.net_result
        self.with_context(allow_fiscal_year_closing_system=True).write({
            'previous_net_result': previous_result,
            'reclose_count': self.reclose_count + 1,
        })
        self.action_generate_closing_entry()
        self.action_post_closing_entry()

        return {
            'name': _('Fiscal Year Closing'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.fiscal.year.closing',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_cancel(self):
        for rec in self:
            rec._ensure_manager()
            if rec.move_id and rec.move_id.state == 'posted':
                raise UserError(_('Posted closing entries cannot be cancelled. Reopen the year to create a reversal/settlement instead.'))
            if rec.move_id:
                rec.move_id.with_context(allow_fiscal_year_closing_update=True).unlink()
            rec.write({'state': 'cancelled'})
            rec._log_audit('cancel', _('Fiscal year closing cancelled.'))
        return True

    @api.model
    def _cron_auto_prepare_year_closing(self):
        today = fields.Date.context_today(self)
        Period = self.env['account.fiscal.year.period'].sudo()
        for company in self.env['res.company'].sudo().search([('auto_generate_closing_draft', '=', True)]):
            Period.generate_missing_periods(company=company, years_back=3, years_forward=1)
            period = Period.search([('company_id', '=', company.id), ('date_from', '=', today)], limit=1)
            if not period:
                continue
            previous = Period.search([('company_id', '=', company.id), ('date_to', '=', today - relativedelta(days=1))], limit=1)
            if not previous or previous.closing_id:
                continue
            closed_states = ('closed', 'locked', 'reclosed')

            if previous.has_posted_entries and previous.closing_state not in closed_states:
                continue
            if not company.year_close_journal_id or not company.retained_earnings_account_id:
                continue
            closing = self.sudo().with_context(allow_fiscal_year_closing_system=True).create({
                'company_id': company.id,
                'fiscal_year_id': previous.id,
                'closing_date': previous.date_to + relativedelta(days=1),
                'journal_id': company.year_close_journal_id.id,
                'retained_earnings_account_id': company.retained_earnings_account_id.id,
                'auto_lock_after_post': company.auto_lock_after_post,
                'reopen_method': company.reopen_method,
                'reopen_adjustment_account_id': company.fiscal_reopen_adjustment_account_id.id,
            })
            closing.sudo().action_generate_closing_entry()
            if company.auto_post_closing_entry:
                closing.sudo().action_post_closing_entry()
        return True


    def unlink(self):
        if self.env.context.get('module_uninstall'):
            return super().unlink()
        raise UserError(_('Fiscal closing records cannot be deleted by anyone. Use the controlled reopen/reclose workflow; the audit trail must remain immutable.'))



class AccountFiscalYearClosingLine(models.Model):
    _name = 'account.fiscal.year.closing.line'
    _description = 'Fiscal Year Closing Line Snapshot'
    _order = 'account_id'

    closing_id = fields.Many2one('account.fiscal.year.closing', required=True, ondelete='cascade')
    account_id = fields.Many2one('account.account', required=True)
    debit = fields.Monetary(currency_field='currency_id')
    credit = fields.Monetary(currency_field='currency_id')
    balance = fields.Monetary(currency_field='currency_id')
    closing_debit = fields.Monetary(currency_field='currency_id')
    closing_credit = fields.Monetary(currency_field='currency_id')
    currency_id = fields.Many2one(related='closing_id.currency_id', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('allow_fiscal_year_closing_system') and not self.env.su:
            raise UserError(_('Fiscal closing snapshot lines are system-generated and cannot be created manually.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('allow_fiscal_year_closing_system'):
            raise UserError(_('Fiscal closing snapshot lines are immutable.'))
        return super().write(vals)

    def unlink(self):
        if self.env.context.get('module_uninstall'):
            return super().unlink()
        if not self.env.context.get('allow_fiscal_year_closing_system'):
            raise UserError(_('Fiscal closing snapshot lines cannot be deleted.'))
        return super().unlink()


class AccountFiscalYearClosingAudit(models.Model):
    _name = 'account.fiscal.year.closing.audit'
    _description = 'Fiscal Year Closing Audit Log'
    _order = 'create_date desc, id desc'

    closing_id = fields.Many2one('account.fiscal.year.closing', required=True, ondelete='cascade')
    action = fields.Selection([
        ('create', 'Create'), ('generate', 'Generate'), ('post', 'Post'), ('lock', 'Lock'),
        ('reopen', 'Reopen'), ('unlock', 'Unlock'), ('check', 'Check'), ('cancel', 'Cancel'), ('system', 'System'),
    ], required=True)
    user_id = fields.Many2one('res.users', required=True, default=lambda self: self.env.user)
    note = fields.Text()
    move_id = fields.Many2one('account.move')
    state = fields.Char()


    def write(self, vals):
        if not self.env.context.get('allow_fiscal_year_closing_update'):
            raise UserError(_('Fiscal year closing audit logs are immutable.'))
        return super().write(vals)

    def unlink(self):
        if self.env.context.get('module_uninstall'):
            return super().unlink()
        if not self.env.context.get('allow_fiscal_year_closing_update'):
            raise UserError(_('Fiscal year closing audit logs cannot be deleted.'))
        return super().unlink()
