# -*- coding: utf-8 -*-
import base64
import io

from odoo import models, fields, api
from odoo.exceptions import UserError
from odoo.tools.misc import format_date


class TrialBalance2Filter(models.Model):
    """Persistent filter record - one per user/company.

    The form view of this record IS the report page: filters at the top,
    inline tree of result lines below. Apply recomputes the lines in
    place. PDF / XLSX export use whatever is currently stored.
    """
    _name = 'trial.balance.2.filter'
    _description = 'Trial Balance 2'

    # ------------------------------------------------------------------
    # Filter fields
    # ------------------------------------------------------------------
    date_from = fields.Date(
        string='Date From', required=True,
        default=lambda self: fields.Date.context_today(self).replace(month=1, day=1),
    )
    date_to = fields.Date(
        string='Date To', required=True,
        default=lambda self: fields.Date.context_today(self).replace(month=12, day=31),
    )
    target_move = fields.Selection(
        [('posted', 'Posted Only'),
         ('all', 'All Entries')],
        string='Target Moves', required=True, default='posted',
    )

    # QuickBooks Desktop-style toolbar options
    date_preset = fields.Selection(
        [('custom', 'Custom'),
         ('this_month', 'This Month'),
         ('last_month', 'Last Month'),
         ('this_year', 'This Fiscal Year'),
         ('last_year', 'Last Fiscal Year')],
        string='Dates', default='last_month',
    )
    sort_by = fields.Selection(
        [('default', 'Default'), ('account', 'Account'), ('name', 'Name')],
        string='Sort By', default='default',
    )
    zoom_percent = fields.Selection(
        [('75', '75%'), ('90', '90%'), ('100', '100%'), ('125', '125%')],
        string='Zoom', default='100',
    )
    header_visible = fields.Boolean(string='Show Header', default=True)
    display_mode = fields.Selection(
        [('not_zero', 'With balance not zero'),
         ('all', 'All')],
        string='Display Accounts', required=True, default='not_zero',
    )
    account_ids = fields.Many2many(
        'account.account',
        'tb2_filter_account_rel', 'filter_id', 'account_id',
        string='Accounts',
    )
    account_code_id = fields.Many2one(
        'account.account',
        string='Account Code',
        domain="[('company_id', '=', company_id)]",
        help='Select by account code. The Account field will be filled automatically.',
    )
    account_id = fields.Many2one(
        'account.account',
        string='Account',
        domain="[('company_id', '=', company_id)]",
        help='Select by account name. The Account Code field will be filled automatically.',
    )
    journal_ids = fields.Many2many(
        'account.journal',
        'tb2_filter_journal_rel', 'filter_id', 'journal_id',
        string='Journals',
    )
    partner_ids = fields.Many2many(
        'res.partner',
        'tb2_filter_partner_rel', 'filter_id', 'partner_id',
        string='Partners',
    )

    # QuickBooks-style customize options
    report_basis = fields.Selection(
        [('accrual', 'Accrual'), ('cash', 'Cash')],
        string='Accounting Method', required=True, default='accrual',
        help='Trial Balance is normally reviewed on accrual basis. Cash basis is provided as a management-style option and limits invoice/bill lines to paid/partly paid documents.',
    )
    group_by_type = fields.Boolean(
        string='Group By Accounting Type', default=False,
        help='Show QuickBooks-style sections such as Assets, Liabilities, Equity, Income, and Expenses.',
    )
    show_detail_lines = fields.Boolean(
        string='Show Transaction Detail', default=False,
        help='When enabled, journal item details are available under each account.',
    )
    hide_zero_sections = fields.Boolean(
        string='Hide Zero Sections', default=True,
    )
    search_text = fields.Char(string='Search Account / Partner / Reference')
    last_generated_on = fields.Datetime(string='Last Generated On', readonly=True)
    report_time = fields.Char(string='Report Time', compute='_compute_report_datetime_display')
    report_date = fields.Char(string='Report Date', compute='_compute_report_datetime_display')
    report_basis_label = fields.Char(string='Report Basis Label', compute='_compute_report_datetime_display')

    period_title = fields.Char(
        string='Period Title',
        compute='_compute_period_title',
    )

    @api.onchange('date_preset')
    def _onchange_date_preset(self):
        """QuickBooks-style Dates dropdown.

        Odoo company fiscal year configuration can be complex; for the
        desktop-like UI we provide practical calendar periods and allow
        users to override From / To manually.
        """
        from datetime import date, timedelta
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.date_preset == 'custom' or not rec.date_preset:
                continue
            if rec.date_preset == 'this_month':
                rec.date_from = today.replace(day=1)
                next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
                rec.date_to = next_month - timedelta(days=1)
            elif rec.date_preset == 'last_month':
                first_this_month = today.replace(day=1)
                last_prev_month = first_this_month - timedelta(days=1)
                rec.date_from = last_prev_month.replace(day=1)
                rec.date_to = last_prev_month
            elif rec.date_preset == 'this_year':
                rec.date_from = today.replace(month=1, day=1)
                rec.date_to = today.replace(month=12, day=31)
            elif rec.date_preset == 'last_year':
                year = today.year - 1
                rec.date_from = date(year, 1, 1)
                rec.date_to = date(year, 12, 31)



    @api.onchange('date_from', 'date_to')
    def _onchange_manual_dates(self):
        for rec in self:
            # Once user manually edits date, keep the dropdown as Custom.
            if rec.date_preset and self.env.context.get('manual_date_change'):
                rec.date_preset = 'custom'

    @api.depends('last_generated_on', 'report_basis')
    def _compute_report_datetime_display(self):
        for rec in self:
            dt_utc = rec.last_generated_on or fields.Datetime.now()
            dt_user = fields.Datetime.context_timestamp(rec, dt_utc)
            rec.report_time = dt_user.strftime('%I:%M %p').lstrip('0')
            rec.report_date = dt_user.strftime('%m/%d/%y')
            rec.report_basis_label = '%s Basis' % (dict(rec._fields['report_basis'].selection).get(rec.report_basis) or 'Accrual')

    @api.depends('date_from', 'date_to')
    def _compute_period_title(self):
        for rec in self:
            if rec.date_from and rec.date_to:
                rec.period_title = "%s - %s" % (
                    format_date(rec.env, rec.date_from),
                    format_date(rec.env, rec.date_to),
                )
            else:
                rec.period_title = 'Selected Period'

    # UI helper: filter card visibility toggle
    show_filters = fields.Boolean(string='Show Filters', default=False)

    # Result lines
    line_ids = fields.One2many(
        'trial.balance.2.line', 'filter_id',
        string='Result Lines',
        domain=[('line_type', '=', 'account')],
    )

    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company,
    )

    # Single-page HTML preview of the whole report (no pagination), shown
    # in the form view instead of the paginated tree. Mirrors the Balance
    # Sheet / Cash Flow preview style.
    report_html = fields.Html(
        string='Report', compute='_compute_report_html', sanitize=False,
    )

    # Header banner only (logo + company + title + date range + user),
    # rendered above the list view so we keep the polished look while the
    # list below provides the per-row General Ledger drill-down button.
    report_header_html = fields.Html(
        string='Report Header', compute='_compute_report_header_html',
        sanitize=False,
    )

    @api.depends('company_id', 'date_from', 'date_to')
    def _compute_report_header_html(self):
        from markupsafe import Markup, escape
        for rec in self:
            logo_html = ''
            if rec.company_id.logo:
                logo_html = (
                    '<img src="/web/image/res.company/%s/logo" '
                    'style="max-height:70px;max-width:160px;"/>'
                ) % rec.company_id.id
            html_doc = (
                '<div style="font-family:Arial,Helvetica,sans-serif;color:#444;'
                'max-width:1100px;margin:auto;margin-bottom:8px;">'
                '<div class="row align-items-center">'
                '<div class="col-3">%s</div>'
                '<div class="col-6 text-center">'
                '<h3 style="font-size:18px;font-weight:600;margin:0 0 4px 0;">%s</h3>'
                '<h4 style="font-size:16px;font-weight:600;margin:0 0 4px 0;color:#1F4E79;">Trial Balance</h4>'
                '<h5 style="font-size:13px;font-weight:500;margin:0;">%s through %s</h5>'
                '</div>'
                '<div class="col-3 text-end"><div><strong>User:</strong> %s</div></div>'
                '</div></div>'
            ) % (
                logo_html,
                escape(rec.company_id.name or ''),
                escape(str(rec.date_from or '')),
                escape(str(rec.date_to or '')),
                escape(rec.env.user.name or ''),
            )
            rec.report_header_html = Markup(html_doc)

    @api.depends('line_ids', 'line_ids.account_name', 'line_ids.opening_balance',
                 'line_ids.debit', 'line_ids.credit', 'line_ids.closing_balance',
                 'date_from', 'date_to')
    def _compute_report_html(self):
        from markupsafe import Markup, escape

        for rec in self:
            currency = rec.company_id.currency_id

            def money(amount):
                return '%s %s' % (format(amount or 0.0, ',.2f'), currency.name or '')

            def money_cell(amount):
                style = 'text-align:right;white-space:nowrap;'
                if (amount or 0.0) < 0:
                    style += 'color:#cc3333;'
                return '<td style="%spadding:6px 10px;border-bottom:1px solid #e5e5e5;">%s</td>' % (
                    style, escape(money(amount)))

            lines = rec.env['trial.balance.2.line'].search(
                [('filter_id', '=', rec.id), ('line_type', '=', 'account')],
                order='sequence, id')

            rows = []
            for line in lines:
                rows.append(
                    '<tr>'
                    '<td style="text-align:center;padding:6px 10px;border-bottom:1px solid #e5e5e5;">%s</td>'
                    '<td style="padding:6px 10px;border-bottom:1px solid #e5e5e5;">%s</td>'
                    '<td style="padding:6px 10px;border-bottom:1px solid #e5e5e5;">%s</td>'
                    '%s%s%s%s'
                    '</tr>' % (
                        escape(line.sl_no or ''),
                        escape(line.account_code or ''),
                        escape(line.account_name or ''),
                        money_cell(line.opening_balance),
                        money_cell(line.debit),
                        money_cell(line.credit),
                        money_cell(line.closing_balance),
                    )
                )

            if not rows:
                rows.append(
                    '<tr><td colspan="7" style="text-align:center;color:#777;padding:25px;">'
                    'Click Search to load the report.</td></tr>')

            totals = rec._get_report_totals()
            total_row = (
                '<tr style="background:#eaf2f8;font-weight:bold;">'
                '<td colspan="3" style="text-align:right;padding:8px 10px;border-top:2px solid #333;">TOTAL</td>'
                '<td style="text-align:right;padding:8px 10px;border-top:2px solid #333;white-space:nowrap;">%s</td>'
                '<td style="text-align:right;padding:8px 10px;border-top:2px solid #333;white-space:nowrap;">%s</td>'
                '<td style="text-align:right;padding:8px 10px;border-top:2px solid #333;white-space:nowrap;">%s</td>'
                '<td style="text-align:right;padding:8px 10px;border-top:2px solid #333;white-space:nowrap;">%s</td>'
                '</tr>' % (
                    escape(money(totals.get('opening_balance', 0.0))),
                    escape(money(totals.get('debit', 0.0))),
                    escape(money(totals.get('credit', 0.0))),
                    escape(money(totals.get('closing_balance', 0.0))),
                )
            )

            logo_html = ''
            if rec.company_id.logo:
                logo_html = '<img src="/web/image/res.company/%s/logo" style="max-height:70px;max-width:160px;"/>' % rec.company_id.id

            html_doc = (
                '<div style="font-family:Arial,Helvetica,sans-serif;color:#444;">'
                '<div style="max-width:1000px;margin:auto;margin-bottom:16px;">'
                '<div class="row align-items-center">'
                '<div class="col-3">%s</div>'
                '<div class="col-6 text-center">'
                '<h3 style="font-size:18px;font-weight:600;margin:0 0 4px 0;">%s</h3>'
                '<h4 style="font-size:16px;font-weight:600;margin:0 0 4px 0;">Trial Balance</h4>'
                '<h5 style="font-size:13px;font-weight:500;margin:0;">%s through %s</h5>'
                '</div>'
                '<div class="col-3 text-end"><div><strong>User:</strong> %s</div></div>'
                '</div></div>'
                '<table style="max-width:1000px;margin:auto;width:100%%;border-collapse:collapse;font-size:13px;">'
                '<thead><tr style="background:#f4f4f4;">'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:center;">Sl No</th>'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:left;">Account ID</th>'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:left;">Account Name</th>'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:right;">Opening Balance</th>'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:right;">Debit</th>'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:right;">Credit</th>'
                '<th style="border-bottom:1px solid #ddd;padding:8px 10px;text-align:right;">Closing Balance</th>'
                '</tr></thead><tbody>%s%s</tbody></table></div>'
            ) % (
                logo_html,
                escape(rec.company_id.name or ''),
                escape(str(rec.date_from or '')),
                escape(str(rec.date_to or '')),
                escape(rec.env.user.name or ''),
                ''.join(rows),
                total_row,
            )
            rec.report_html = Markup(html_doc)


    def write(self, vals):
        res = super().write(vals)
        if 'show_detail_lines' in vals:
            for rec in self:
                detail_lines = rec.env['trial.balance.2.line'].search([
                    ('filter_id', '=', rec.id),
                    ('line_type', '=', 'detail'),
                ])
                if detail_lines:
                    detail_lines.write({'is_collapsed': not rec.show_detail_lines})

        # Make Accrual/Cash and other toolbar filters actually refresh the report
        # when the user changes the field and clicks away/saves. Buttons also recompute.
        recompute_fields = {
            'report_basis', 'date_from', 'date_to', 'target_move', 'display_mode',
            'account_ids', 'account_id', 'account_code_id', 'journal_ids', 'partner_ids', 'group_by_type',
            'hide_zero_sections', 'sort_by', 'search_text'
        }
        if not self.env.context.get('tb2_skip_auto_compute') and recompute_fields.intersection(vals):
            for rec in self:
                if rec.date_from and rec.date_to:
                    rec.with_context(tb2_skip_auto_compute=True)._compute_lines()
        return res

    # ------------------------------------------------------------------
    # Open the user's report page (called by the menu)
    # ------------------------------------------------------------------
    @api.model
    def action_open_report(self):
        """Find or create the current user's filter record and open it
        in form view. The user always lands on their own report page."""
        rec = self.search([
            ('create_uid', '=', self.env.uid),
            ('company_id', '=', self.env.company.id),
        ], limit=1)
        if not rec:
            rec = self.create({})
        return {
            'name': 'Trial Balance 2',
            'type': 'ir.actions.act_window',
            'res_model': 'trial.balance.2.filter',
            'view_mode': 'form',
            'res_id': rec.id,
            'target': 'current',
            'context': {'create': False, 'edit': True},
        }

    # ------------------------------------------------------------------
    # Toggle the filter card
    # ------------------------------------------------------------------
    def action_toggle_filters(self):
        for rec in self:
            rec.show_filters = not rec.show_filters
        return False  # stay on the same page

    def action_toggle_header(self):
        for rec in self:
            rec.header_visible = not rec.header_visible
        return False

    def action_refresh(self):
        self.ensure_one()
        self._compute_lines()
        return self._reload_action()

    @api.onchange('report_basis')
    def _onchange_report_basis(self):
        # Immediate visual refresh after switching Accrual/Cash on an existing report record.
        for rec in self:
            if rec.id and rec.date_from and rec.date_to:
                rec._compute_lines()

    @api.onchange('show_detail_lines')
    def _onchange_show_detail_lines(self):
        # Keep visible transaction rows in sync with the checkbox.
        # If unticked after expanding rows, hide all detail rows immediately.
        # If ticked, show all detail rows immediately.
        for rec in self:
            details = rec.env['trial.balance.2.line'].search([
                ('filter_id', '=', rec.id),
                ('line_type', '=', 'detail'),
            ])
            if details:
                details.write({'is_collapsed': not rec.show_detail_lines})

    @api.onchange('account_code_id')
    def _onchange_account_code_id(self):
        for rec in self:
            if rec.account_code_id:
                rec.account_id = rec.account_code_id
                rec.account_ids = [(6, 0, rec.account_code_id.ids)]
            elif not rec.account_id:
                rec.account_ids = [(5, 0, 0)]

    @api.onchange('account_id')
    def _onchange_account_id(self):
        for rec in self:
            if rec.account_id:
                rec.account_code_id = rec.account_id
                rec.account_ids = [(6, 0, rec.account_id.ids)]
            elif not rec.account_code_id:
                rec.account_ids = [(5, 0, 0)]

    def _get_selected_accounts(self):
        self.ensure_one()
        account = self.account_id or self.account_code_id
        if account:
            return account
        if self.account_ids:
            return self.account_ids
        return self.env['account.account'].search([
            ('company_id', '=', self.env.company.id)
        ])

    def action_reset_search(self):
        for rec in self:
            rec.account_id = False
            rec.account_code_id = False
            rec.account_ids = [(5, 0, 0)]
            rec._compute_lines()
        return self._reload_action()

    def action_comment_report(self):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': 'Comment on Report', 'message': 'Report comment workflow can be connected to mail chatter in the next step.', 'type': 'info', 'sticky': False},
        }

    def action_memorize_report(self):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': 'Memorize Report', 'message': 'Current filters are already saved on this report page for your user/company.', 'type': 'success', 'sticky': False},
        }

    def action_email_report(self):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': 'E-mail', 'message': 'Use Print to generate PDF first. Direct email can be added after you confirm the email template.', 'type': 'info', 'sticky': False},
        }

    def action_expand_all(self):
        self.ensure_one()
        self.env['trial.balance.2.line'].search([
            ('filter_id', '=', self.id),
            ('line_type', '=', 'detail'),
        ]).write({'is_collapsed': False})
        self.env['trial.balance.2.line'].search([
            ('filter_id', '=', self.id),
            ('line_type', '=', 'account'),
        ]).write({'is_collapsed': False})
        return self._reload_action()

    def action_collapse_all(self):
        self.ensure_one()
        self.env['trial.balance.2.line'].search([
            ('filter_id', '=', self.id),
            ('line_type', '=', 'detail'),
        ]).write({'is_collapsed': True})
        return self._reload_action()

    def _reload_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'trial.balance.2.filter',
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'current',
            'context': {'create': False, 'edit': True},
        }

    # ------------------------------------------------------------------
    # Internal: domain builder + move classifier
    # ------------------------------------------------------------------
    def _build_domain(self):
        self.ensure_one()
        accounts = self._get_selected_accounts()
        if not accounts:
            raise UserError("No accounts found for this company.")

        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
            ('company_id', '=', self.env.company.id),
        ]
        if self.target_move == 'posted':
            domain.append(('parent_state', '=', 'posted'))
        else:
            domain.append(('parent_state', 'in', ('posted', 'draft')))
        if self.journal_ids:
            domain.append(('journal_id', 'in', self.journal_ids.ids))
        if self.partner_ids:
            domain.append(('partner_id', 'in', self.partner_ids.ids))
        return domain

    @api.model
    def _classify_move(self, move):
        if move.payment_id:
            return 'payment'
        return {
            'out_invoice': 'invoice',
            'out_refund': 'refund',
            'in_invoice': 'bill',
            'in_refund': 'bill_refund',
        }.get(move.move_type, 'entry')

    # ------------------------------------------------------------------
    # Compute the lines
    # ------------------------------------------------------------------
    def _get_base_domain_and_accounts(self):
        """Common domain without any date condition.

        Used for:
        * Initial Balance: entries before date_from
        * Period Movement: entries from date_from to date_to
        """
        self.ensure_one()
        accounts = self._get_selected_accounts()
        if not accounts:
            raise UserError("No accounts found for this company.")

        domain = [
            ('account_id', 'in', accounts.ids),
            ('company_id', '=', self.env.company.id),
        ]
        if self.target_move == 'posted':
            domain.append(('parent_state', '=', 'posted'))
        else:
            domain.append(('parent_state', 'in', ('posted', 'draft')))
        if self.journal_ids:
            domain.append(('journal_id', 'in', self.journal_ids.ids))
        if self.partner_ids:
            domain.append(('partner_id', 'in', self.partner_ids.ids))
        if self.report_basis == 'cash':
            # QuickBooks-style management cash basis:
            # - normal journal entries/payments remain included (move_type='entry')
            # - customer/vendor invoice lines are included only when the document is paid/in payment/partial
            # This makes Cash Basis different from Accrual for unpaid invoices/bills.
            domain += [
                '|',
                ('move_id.move_type', '=', 'entry'),
                ('move_id.payment_state', 'in', ('paid', 'in_payment', 'partial')),
            ]
        return domain, accounts

    @staticmethod
    def _split_balance(balance):
        """Return debit/credit columns from a signed balance."""
        if balance >= 0:
            return balance, 0.0
        return 0.0, abs(balance)

    @api.model
    def _get_account_section(self, account):
        account_type = account.account_type or ''
        mapping = {
            'asset_receivable': ('Assets', 10),
            'asset_cash': ('Assets', 10),
            'asset_current': ('Assets', 10),
            'asset_non_current': ('Assets', 10),
            'asset_prepayments': ('Assets', 10),
            'asset_fixed': ('Assets', 10),
            'liability_payable': ('Liabilities', 20),
            'liability_credit_card': ('Liabilities', 20),
            'liability_current': ('Liabilities', 20),
            'liability_non_current': ('Liabilities', 20),
            'equity': ('Equity', 30),
            'equity_unaffected': ('Equity', 30),
            'income': ('Income', 40),
            'income_other': ('Other Income', 50),
            'expense': ('Expenses', 60),
            'expense_depreciation': ('Expenses', 60),
            'expense_direct_cost': ('Cost of Goods Sold', 55),
        }
        return mapping.get(account_type, ('Other Accounts', 99))

    def _compute_lines(self):
        """Build account-wise Trial Balance rows with optional journal drill-down.

        Visible by default:
        * one bold/group row per account only

        When the user clicks the expand icon on an account row:
        * the corresponding journal items for that account/date range are shown
          under the account row.
        """
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError("'Date From' must be earlier than 'Date To'.")

        Line = self.env['trial.balance.2.line']
        MoveLine = self.env['account.move.line']
        Line.search([('filter_id', '=', self.id)]).unlink()

        currency = self.env.company.currency_id
        accounts = self._get_selected_accounts()
        if not accounts:
            raise UserError("No accounts found for this company.")

        base_domain = [
            ('company_id', '=', self.env.company.id),
            ('account_id', 'in', accounts.ids),
        ]
        if self.target_move == 'posted':
            base_domain.append(('parent_state', '=', 'posted'))
        else:
            base_domain.append(('parent_state', 'in', ('posted', 'draft')))
        if self.journal_ids:
            base_domain.append(('journal_id', 'in', self.journal_ids.ids))
        if self.partner_ids:
            base_domain.append(('partner_id', 'in', self.partner_ids.ids))
        # Never treat fiscal year closing entries as operational activity.
        # They are technical carry-forward moves used to transfer P&L result to equity.

        if self.report_basis == 'cash':
            base_domain += [
                '|',
                ('move_id.move_type', '=', 'entry'),
                ('move_id.payment_state', 'in', ('paid', 'in_payment', 'partial')),
            ]
        opening_domain = list(base_domain)

        period_domain = list(base_domain)
        period_domain.append(
            ('move_id.is_fiscal_year_closing', '=', False)
        )
        # Balance-sheet accounts: normal accumulated opening before date_from.
        # P&L accounts: opening only from the current fiscal-year start to date_from - 1.
        # This prevents prior-year closed P&L balances and Jan-1 closing entries from
        # making inactive expense/income accounts appear in the new year.
        pl_accounts = accounts.filtered(lambda a: (a.account_type or '').startswith(('income', 'expense')))
        bs_accounts = accounts - pl_accounts
        opening_groups = []
        if bs_accounts:
            # Normal opening for Balance Sheet accounts before date_from
            opening_groups += MoveLine.read_group(
                opening_domain + [
                    ('account_id', 'in', bs_accounts.ids),
                    ('date', '<', self.date_from),
                ],
                ['debit:sum', 'credit:sum', 'account_id'],
                ['account_id'],
                lazy=False,
            )

            # Fiscal closing entry dated on date_from should affect opening,
            # not period movement.
            opening_groups += MoveLine.read_group(
                opening_domain + [
                    ('account_id', 'in', bs_accounts.ids),
                    ('date', '=', self.date_from),
                    ('move_id.is_fiscal_year_closing', '=', True),
                ],
                ['debit:sum', 'credit:sum', 'account_id'],
                ['account_id'],
                lazy=False,
            )
        period_groups = MoveLine.read_group(
            period_domain + [('date', '>=', self.date_from), ('date', '<=', self.date_to)],
            ['debit:sum', 'credit:sum', 'account_id'],
            ['account_id'],
            lazy=False,
        )

        opening_map = {}

        for row in opening_groups:
            if not row.get('account_id'):
                continue

            acc_id = row['account_id'][0]

            if acc_id not in opening_map:
                opening_map[acc_id] = {
                    'debit': 0.0,
                    'credit': 0.0,
                }

            opening_map[acc_id]['debit'] += row.get('debit', 0.0) or 0.0
            opening_map[acc_id]['credit'] += row.get('credit', 0.0) or 0.0
        period_map = {
            row['account_id'][0]: {
                'debit': row.get('debit', 0.0) or 0.0,
                'credit': row.get('credit', 0.0) or 0.0,
            }
            for row in period_groups if row.get('account_id')
        }

        vals_list = []
        sl_no = 1
        for account in accounts.sorted(key=lambda a: (a.code or '', a.name or '')):
            opening_debit = opening_map.get(account.id, {}).get('debit', 0.0)
            opening_credit = opening_map.get(account.id, {}).get('credit', 0.0)
            debit = period_map.get(account.id, {}).get('debit', 0.0)
            credit = period_map.get(account.id, {}).get('credit', 0.0)

            opening_balance = opening_debit - opening_credit
            closing_balance = opening_balance + debit - credit

            if self.display_mode == 'not_zero' and not any([
                round(opening_balance, 2),
                round(debit, 2),
                round(credit, 2),
                round(closing_balance, 2),
            ]):
                continue

            account_sequence = sl_no * 1000
            vals_list.append({
                'filter_id': self.id,
                'sequence': account_sequence,
                'sl_no': str(sl_no),
                'is_group': True,
                'line_type': 'account',
                'level': 0,
                'is_collapsed': False,
                'account_id': account.id,
                'account_code': account.code,
                'account_name': account.name,
                'opening_balance': opening_balance,
                'debit': debit,
                'credit': credit,
                'closing_balance': closing_balance,
                'balance': closing_balance,
                'currency_id': currency.id,
                'company_id': self.company_id.id,
            })

            # Trial Balance shows only account-wise summary rows.
            # Use the row button to open General Ledger for this account and period.
            sl_no += 1

        if vals_list:
            Line.create(vals_list)
        self.last_generated_on = fields.Datetime.now()


    def _get_report_totals(self):
        """Return totals from the currently displayed Trial Balance lines.

        IMPORTANT: Do not search account.move.line again here. The screen,
        PDF, and XLSX must show exactly the same accounts and totals.
        """
        self.ensure_one()
        lines = self.env['trial.balance.2.line'].search([
            ('filter_id', '=', self.id),
            ('line_type', '=', 'account'),
        ], order='sequence, id')
        return {
            'opening_balance': sum(lines.mapped('opening_balance')),
            'debit': sum(lines.mapped('debit')),
            'credit': sum(lines.mapped('credit')),
            'closing_balance': sum(lines.mapped('closing_balance')),
        }

    # ------------------------------------------------------------------
    # Apply: recompute lines and stay on the same page
    # ------------------------------------------------------------------
    def action_generate(self):
        self.ensure_one()
        self._compute_lines()
        return self._reload_action()

    # ------------------------------------------------------------------
    # PDF
    # ------------------------------------------------------------------
    def action_print_pdf(self):
        self.ensure_one()
        self._compute_lines()
        return self.env.ref(
            'financial_reports.action_report_trial_balance_2'
        ).report_action(self)

    # ------------------------------------------------------------------
    # XLSX
    # ------------------------------------------------------------------
    def action_export_xlsx(self):
        self.ensure_one()
        self._compute_lines()

        try:
            import xlsxwriter
        except ImportError:
            raise UserError("Python package 'xlsxwriter' is required for XLSX export. Install it with: pip install xlsxwriter")

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Trial Balance')
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(left=0.25, right=0.25, top=0.35, bottom=0.35)

        company_fmt = workbook.add_format({'bold': True, 'font_size': 10, 'align': 'left'})
        title_fmt = workbook.add_format({'bold': True, 'font_size': 15, 'align': 'center', 'font_color': '#1F4E79'})
        sub_fmt = workbook.add_format({'bold': True, 'font_size': 9, 'align': 'left'})
        header_fmt = workbook.add_format({'bold': True, 'align': 'center', 'border': 1})
        text_fmt = workbook.add_format({'font_size': 9, 'border': 1})
        date_fmt = workbook.add_format({'font_size': 9, 'num_format': 'dd/mm/yyyy', 'border': 1})
        amount_fmt = workbook.add_format({'font_size': 9, 'num_format': '#,##0.00', 'align': 'right', 'border': 1})

        sheet.set_column('A:A', 8)
        sheet.set_column('B:B', 16)
        sheet.set_column('C:C', 35)
        sheet.set_column('D:G', 18)

        # Header: company, logo if available, period, user.
        if self.company_id.logo:
            try:
                import tempfile, os
                logo_data = base64.b64decode(self.company_id.logo)
                tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.png')
                tmp.write(logo_data)
                tmp.close()
                sheet.insert_image('A1', tmp.name, {'x_scale': 0.35, 'y_scale': 0.35})
            except Exception:
                pass

        sheet.write('A1', self.company_id.name or '', company_fmt)
        sheet.merge_range('A3:G3', 'Trial Balance', title_fmt)
        sheet.write('A5', 'Date From', sub_fmt)
        sheet.write('B5', str(self.date_from or ''), sub_fmt)
        sheet.write('A6', 'Date To', sub_fmt)
        sheet.write('B6', str(self.date_to or ''), sub_fmt)
        sheet.write('G5', 'User ID', sub_fmt)
        sheet.write('H5', self.env.user.login or str(self.env.user.id), sub_fmt)
        sheet.write('G6', 'User Name', sub_fmt)
        sheet.write('H6', self.env.user.name or '', sub_fmt)

        row = 8
        headers = ['Sl No', 'Account ID', 'Account Name', 'Opening Balance', 'Debit', 'Credit', 'Closing Balance']
        for col, header in enumerate(headers):
            sheet.write(row, col, header, header_fmt)
        row += 1

        lines = self.env['trial.balance.2.line'].search([('filter_id', '=', self.id), ('line_type', '=', 'account')], order='sequence, id')
        for line in lines:
            sheet.write(row, 0, line.sl_no or '', text_fmt)
            sheet.write(row, 1, line.account_code or '', text_fmt)
            sheet.write(row, 2, line.account_name or '', text_fmt)
            sheet.write_number(row, 3, line.opening_balance or 0.0, amount_fmt)
            sheet.write_number(row, 4, line.debit or 0.0, amount_fmt)
            sheet.write_number(row, 5, line.credit or 0.0, amount_fmt)
            sheet.write_number(row, 6, line.closing_balance or 0.0, amount_fmt)
            row += 1

        total_fmt = workbook.add_format({'bold': True, 'font_size': 9, 'num_format': '#,##0.00', 'align': 'right', 'border': 1, 'top': 2})
        total_label_fmt = workbook.add_format({'bold': True, 'font_size': 9, 'align': 'right', 'border': 1, 'top': 2})
        totals = self._get_report_totals()
        sheet.merge_range(row, 0, row, 2, 'TOTAL', total_label_fmt)
        sheet.write_number(row, 3, totals.get('opening_balance') or 0.0, total_fmt)
        sheet.write_number(row, 4, totals.get('debit') or 0.0, total_fmt)
        sheet.write_number(row, 5, totals.get('credit') or 0.0, total_fmt)
        sheet.write_number(row, 6, totals.get('closing_balance') or 0.0, total_fmt)

        workbook.close()
        output.seek(0)
        xlsx_data = output.read()
        output.close()

        filename = f"Trial_Balance_{self.date_from}_{self.date_to}.xlsx"
        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'type': 'binary',
            'datas': base64.b64encode(xlsx_data),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }
