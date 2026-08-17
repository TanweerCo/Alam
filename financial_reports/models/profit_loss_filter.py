# -*- coding: utf-8 -*-
import base64
import html
import io
import json
from urllib.parse import quote
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class ProfitLossFilter(models.Model):
    _name = 'profit.loss.filter'
    _description = 'Profit and Loss Report'

    date_from = fields.Date(string='Date From', required=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1))
    date_to = fields.Date(string='Date To', required=True, default=lambda self: fields.Date.context_today(self).replace(month=12, day=31))
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    line_ids = fields.One2many('profit.loss.line', 'filter_id', string='Profit and Loss Lines')
    report_html = fields.Html(string='Report Preview', compute='_compute_report_html', sanitize=False)
    show_previous_year = fields.Boolean(string='Previous Year', help='Enable to show last year Profit and Loss as an extra comparison column.')

    @api.model
    def action_open_report(self):
        rec = self.search([('create_uid', '=', self.env.uid), ('company_id', '=', self.env.company.id)], limit=1, order='id desc')
        if not rec:
            rec = self.create({'company_id': self.env.company.id})
            rec.action_generate()
        return {'type': 'ir.actions.act_window', 'name': 'Profit and Loss', 'res_model': self._name, 'res_id': rec.id, 'view_mode': 'form', 'target': 'current'}

    def _get_revenue_accounts(self):
        self.ensure_one()
        return self.env['account.account'].search([('company_id', '=', self.company_id.id), ('account_type', '=', 'income'), ('deprecated', '=', False)], order='code, name')

    def _get_other_income_accounts(self):
        self.ensure_one()
        return self.env['account.account'].search([('company_id', '=', self.company_id.id), ('account_type', '=', 'income_other'), ('deprecated', '=', False)], order='code, name')

    def _get_cost_revenue_accounts(self):
        self.ensure_one()
        return self.env['account.account'].search([('company_id', '=', self.company_id.id), ('account_type', '=', 'expense_direct_cost'), ('deprecated', '=', False)], order='code, name')

    def _get_expense_accounts(self):
        self.ensure_one()
        return self.env['account.account'].search([('company_id', '=', self.company_id.id), ('account_type', '=', 'expense'), ('deprecated', '=', False)], order='code, name')

    def _get_retained_earnings_accounts(self):
        self.ensure_one()
        accounts = self.env['account.account'].search([('company_id', '=', self.company_id.id), ('account_type', '=', 'equity_unaffected'), ('deprecated', '=', False)], order='code, name')
        if not accounts:
            accounts = self.env['account.account'].search([('company_id', '=', self.company_id.id), ('account_type', 'in', ['equity', 'equity_unaffected']), ('name', 'ilike', 'retained'), ('deprecated', '=', False)], order='code, name')
        return accounts

    def _get_retained_earnings_balance(self, date_from=None):
        self.ensure_one()
        date_from = date_from or self.date_from
        accounts = self._get_retained_earnings_accounts()
        if not accounts:
            return 0.0
        grouped = self.env['account.move.line'].read_group([('company_id', '=', self.company_id.id), ('account_id', 'in', accounts.ids), ('date', '<', date_from), ('parent_state', '=', 'posted'), ('move_id.is_fiscal_year_closing', '=', False)], ['debit:sum', 'credit:sum'], [])
        debit = grouped[0].get('debit') or 0.0 if grouped else 0.0
        credit = grouped[0].get('credit') or 0.0 if grouped else 0.0
        return credit - debit

    def _get_posted_move_domain(self, account):
        self.ensure_one()
        return [('company_id', '=', self.company_id.id), ('account_id', '=', account.id), ('date', '>=', self.date_from), ('date', '<=', self.date_to), ('parent_state', '=', 'posted'), ('move_id.is_fiscal_year_closing', '=', False)]

    def _get_account_period_balance(self, account, balance_sign='credit'):
        self.ensure_one()
        return self._get_account_balance_for_period(account, self.date_from, self.date_to, balance_sign)

    def _get_account_balance_for_period(self, account, date_from, date_to, balance_sign='credit'):
        self.ensure_one()
        domain = [
            ('company_id', '=', self.company_id.id),
            ('account_id', '=', account.id),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
            ('parent_state', '=', 'posted'),
            ('move_id.is_fiscal_year_closing', '=', False),
        ]
        grouped = self.env['account.move.line'].read_group(domain, ['debit:sum', 'credit:sum'], [])
        debit = grouped[0].get('debit') or 0.0 if grouped else 0.0
        credit = grouped[0].get('credit') or 0.0 if grouped else 0.0
        return (debit - credit) if balance_sign == 'debit' else (credit - debit)

    def _get_previous_period_dates(self):
        self.ensure_one()
        if not self.date_from or not self.date_to:
            return False, False
        return self.date_from - relativedelta(years=1), self.date_to - relativedelta(years=1)

    def _get_previous_account_amount(self, line):
        self.ensure_one()
        if not line.account_id:
            return 0.0
        prev_from, prev_to = self._get_previous_period_dates()
        if not prev_from or not prev_to:
            return 0.0
        name = (line.account_name or '').strip()
        # Revenue and Other Income are credit-nature. Cost of Revenue and Expenses are debit-nature.
        revenue_accounts = self._get_accounts_between_sections('1) Revenue', '2) Cost of Revenue')
        cost_accounts = self._get_accounts_between_sections('2) Cost of Revenue', '3) Expenses')
        expense_accounts = self._get_accounts_between_sections('3) Expenses', '4) Other Income')
        other_income_accounts = self._get_accounts_between_sections('4) Other Income', '5) Retained Earnings')
        if line in revenue_accounts or line in other_income_accounts:
            sign = 'credit'
        elif line in cost_accounts or line in expense_accounts:
            sign = 'debit'
        else:
            sign = 'credit'
        return self._get_account_balance_for_period(line.account_id, prev_from, prev_to, sign)

    def _get_previous_summary_values(self):
        self.ensure_one()
        prev_from, prev_to = self._get_previous_period_dates()
        values = {
            'Total Income': 0.0,
            'Total Cost': 0.0,
            'Gross Profit': 0.0,
            'Total Expense': 0.0,
            'Net Ordinary Income': 0.0,
            'Total Other Income': 0.0,
            'Net Profit': 0.0,
            'Accumulated Profit': 0.0,
            'Retained Earnings': 0.0,
        }
        if not prev_from or not prev_to:
            return values
        total_income = sum(self._get_account_balance_for_period(acc, prev_from, prev_to, 'credit') for acc in self._get_revenue_accounts())
        total_cost = sum(self._get_account_balance_for_period(acc, prev_from, prev_to, 'debit') for acc in self._get_cost_revenue_accounts())
        gross_profit = total_income - total_cost
        total_expense = sum(self._get_account_balance_for_period(acc, prev_from, prev_to, 'debit') for acc in self._get_expense_accounts())
        net_ordinary_income = gross_profit - total_expense
        total_other_income = sum(self._get_account_balance_for_period(acc, prev_from, prev_to, 'credit') for acc in self._get_other_income_accounts())
        net_profit = net_ordinary_income + total_other_income
        accumulated_profit = self._get_retained_earnings_balance(prev_from)
        values.update({
            'Total Income': total_income,
            'Total Cost': total_cost,
            'Gross Profit': gross_profit,
            'Total Expense': total_expense,
            'Net Ordinary Income': net_ordinary_income,
            'Total Other Income': total_other_income,
            'Net Profit': net_profit,
            'Accumulated Profit': accumulated_profit,
            'Retained Earnings': net_profit + accumulated_profit,
        })
        return values

    def _append_line(self, vals, seq, name, currency, line_type='account', amount=0.0, account=None, sl_no=''):
        vals.append({'filter_id': self.id, 'sequence': seq, 'sl_no': sl_no or '', 'line_type': line_type, 'account_id': account.id if account else False, 'account_code': account.code if account else '', 'account_name': name, 'final_balance': amount, 'currency_id': currency.id, 'company_id': self.company_id.id})
        return seq + 1

    def action_generate(self):
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_from > rec.date_to:
                raise UserError('Date From cannot be greater than Date To.')
            rec.line_ids.unlink()
            currency = rec.company_id.currency_id
            vals = []
            seq = 1
            seq = rec._append_line(vals, seq, '1) Revenue', currency, line_type='section')
            total_income = 0.0
            sl = 1
            for account in rec._get_revenue_accounts():
                amount = rec._get_account_period_balance(account, 'credit')
                if currency.is_zero(amount):
                    continue
                total_income += amount
                seq = rec._append_line(vals, seq, account.name, currency, amount=amount, account=account, sl_no=str(sl)); sl += 1
            seq = rec._append_line(vals, seq, 'Total Income', currency, line_type='total', amount=total_income); seq += 1

            seq = rec._append_line(vals, seq, '2) Cost of Revenue', currency, line_type='section')
            total_cost = 0.0
            sl = 1
            for account in rec._get_cost_revenue_accounts():
                amount = rec._get_account_period_balance(account, 'debit')
                if currency.is_zero(amount):
                    continue
                total_cost += amount
                seq = rec._append_line(vals, seq, account.name, currency, amount=amount, account=account, sl_no=str(sl)); sl += 1
            seq = rec._append_line(vals, seq, 'Total Cost', currency, line_type='total', amount=total_cost)
            gross_profit = total_income - total_cost
            seq = rec._append_line(vals, seq, 'Gross Profit', currency, line_type='total', amount=gross_profit); seq += 1

            seq = rec._append_line(vals, seq, '3) Expenses', currency, line_type='section')
            total_expense = 0.0
            sl = 1
            for account in rec._get_expense_accounts():
                amount = rec._get_account_period_balance(account, 'debit')
                if currency.is_zero(amount):
                    continue
                total_expense += amount
                seq = rec._append_line(vals, seq, account.name, currency, amount=amount, account=account, sl_no=str(sl)); sl += 1
            seq = rec._append_line(vals, seq, 'Total Expense', currency, line_type='total', amount=total_expense)
            net_ordinary_income = gross_profit - total_expense
            seq = rec._append_line(vals, seq, 'Net Ordinary Income', currency, line_type='total', amount=net_ordinary_income); seq += 1

            seq = rec._append_line(vals, seq, '4) Other Income', currency, line_type='section')
            total_other_income = 0.0
            sl = 1
            for account in rec._get_other_income_accounts():
                amount = rec._get_account_period_balance(account, 'credit')
                if currency.is_zero(amount):
                    continue
                total_other_income += amount
                seq = rec._append_line(vals, seq, account.name, currency, amount=amount, account=account, sl_no=str(sl)); sl += 1
            seq = rec._append_line(vals, seq, 'Total Other Income', currency, line_type='total', amount=total_other_income)
            net_profit = net_ordinary_income + total_other_income
            seq = rec._append_line(vals, seq, 'Net Profit', currency, line_type='total', amount=net_profit); seq += 1

            seq = rec._append_line(vals, seq, '5) Retained Earnings', currency, line_type='section')
            accumulated_profit = rec._get_retained_earnings_balance()
            seq = rec._append_line(vals, seq, 'Accumulated Profit', currency, line_type='total', amount=accumulated_profit)
            seq = rec._append_line(vals, seq, 'Retained Earnings', currency, line_type='total', amount=net_profit + accumulated_profit)
            self.env['profit.loss.line'].create(vals)
        return True

    def action_reset_search(self):
        for rec in self:
            today = fields.Date.context_today(rec)
            rec.write({'date_from': today.replace(month=1, day=1), 'date_to': today.replace(month=12, day=31)})
            rec.action_generate()
        return True

    def action_print_pdf(self):
        self.ensure_one(); self.action_generate()
        return self.env.ref('financial_reports.action_report_profit_loss').report_action(self)

    def _format_amount(self, amount):
        self.ensure_one()
        return '%s %s' % (format(amount or 0.0, ',.2f'), self.company_id.currency_id.name or '')

    def _plain_amount(self, amount):
        self.ensure_one()
        return format(amount or 0.0, ',.2f')

    def _get_amount_by_name(self, name):
        self.ensure_one()
        line = self.line_ids.filtered(lambda l: (l.account_name or '').strip().lower() == name.lower())[:1]
        return line.final_balance if line else 0.0

    def _get_accounts_between_sections(self, start_title, end_title=None):
        self.ensure_one()
        lines = self.line_ids.sorted(lambda l: (l.sequence, l.id))
        started = False
        result = self.env['profit.loss.line']
        for line in lines:
            name = (line.account_name or '').strip()
            if name == start_title and line.line_type == 'section':
                started = True
                continue
            if started and end_title and name == end_title and line.line_type == 'section':
                break
            if started and line.line_type == 'account':
                result |= line
        return result

    def _get_report_display_rows(self):
        self.ensure_one()
        revenue_accounts = self._get_accounts_between_sections('1) Revenue', '2) Cost of Revenue')
        cost_accounts = self._get_accounts_between_sections('2) Cost of Revenue', '3) Expenses')
        expense_accounts = self._get_accounts_between_sections('3) Expenses', '4) Other Income')
        other_income_accounts = self._get_accounts_between_sections('4) Other Income', '5) Retained Earnings')
        total_income = self._get_amount_by_name('Total Income')
        total_cost = self._get_amount_by_name('Total Cost')
        gross_profit = self._get_amount_by_name('Gross Profit')
        total_expense = self._get_amount_by_name('Total Expense')
        net_ordinary_income = self._get_amount_by_name('Net Ordinary Income')
        total_other_income = self._get_amount_by_name('Total Other Income')
        net_profit = self._get_amount_by_name('Net Profit')
        accumulated_profit = self._get_amount_by_name('Accumulated Profit')
        retained_earnings = self._get_amount_by_name('Retained Earnings')
        prev = self._get_previous_summary_values() if self.show_previous_year else {}

        def prev_account(line):
            return self._get_previous_account_amount(line) if self.show_previous_year else False

        def row(kind, label, amount=False, code='', previous=False, account_id=False):
            return {'kind': kind, 'label': label, 'amount': amount, 'code': code, 'previous_amount': previous, 'account_id': account_id}

        rows = []
        rows.append(row('section', 'Income', False, previous=False))
        rows.append(row('bold', 'Gross Profit', gross_profit, previous=prev.get('Gross Profit', False)))
        rows.append(row('group', 'Operating Income', total_income, previous=prev.get('Total Income', False)))
        for line in revenue_accounts:
            rows.append(row('account', line.account_name, line.final_balance, code=line.account_code, previous=prev_account(line), account_id=line.account_id.id))
        rows.append(row('group', 'Cost of Revenue', total_cost, previous=prev.get('Total Cost', False)))
        for line in cost_accounts:
            rows.append(row('account', line.account_name, line.final_balance, code=line.account_code, previous=prev_account(line), account_id=line.account_id.id))
        rows.append(row('bold', 'Total Gross Profit', gross_profit, previous=prev.get('Gross Profit', False)))
        rows.append(row('group', 'Other Income', total_other_income, previous=prev.get('Total Other Income', False)))
        for line in other_income_accounts:
            rows.append(row('account', line.account_name, line.final_balance, code=line.account_code, previous=prev_account(line), account_id=line.account_id.id))
        rows.append(row('bold', 'Total Income', total_income + total_other_income, previous=prev.get('Total Income', 0.0) + prev.get('Total Other Income', 0.0) if self.show_previous_year else False))
        rows.append(row('section', 'Expenses', False, previous=False))
        rows.append(row('group', 'Expenses', total_expense, previous=prev.get('Total Expense', False)))
        for line in expense_accounts:
            rows.append(row('account', line.account_name, line.final_balance, code=line.account_code, previous=prev_account(line), account_id=line.account_id.id))
        rows.append(row('bold_grey', 'Total Expenses', total_expense, previous=prev.get('Total Expense', False)))
        rows.append(row('bold', 'Net Ordinary Income', net_ordinary_income, previous=prev.get('Net Ordinary Income', False)))
        rows.append(row('top_total', 'Net Profit', net_profit, previous=prev.get('Net Profit', False)))
        rows.append(row('section', 'Retained Earnings', False, previous=False))
        rows.append(row('normal', 'Accumulated Profit', accumulated_profit, previous=prev.get('Accumulated Profit', False)))
        rows.append(row('bold_grey', 'Retained Earnings', retained_earnings, previous=prev.get('Retained Earnings', False)))
        return rows


    def _get_general_ledger_url(self, account_id):
        """Build a same-screen URL that opens only the selected account journal items.

        This does not open a second P&L table. The button is rendered inside the
        report preview itself. A temporary act_window is created with the exact
        domain, so Odoo opens Journal Items filtered by:
        selected account + selected period + posted entries + current company.
        """
        self.ensure_one()
        if not account_id:
            return '#'

        account_id = int(account_id)
        account = self.env['account.account'].browse(account_id).exists()
        if not account:
            return '#'

        domain = [
            ('company_id', '=', self.company_id.id),
            ('account_id', '=', account.id),
            ('date', '>=', fields.Date.to_string(self.date_from)),
            ('date', '<=', fields.Date.to_string(self.date_to)),
            ('parent_state', '=', 'posted'),
        ]
        context = {
            'search_default_account_id': account.id,
            'default_account_id': account.id,
            'default_company_id': self.company_id.id,
            'create': False,
            'delete': False,
        }

        # Keep one reusable action per report/account/period. Do not use raw URL
        # domains because Odoo 17 can ignore them and fall back to Discuss/all lines.
        key = 'profit_loss_gl_%s_%s_%s_%s' % (
            self.id, account.id, fields.Date.to_string(self.date_from), fields.Date.to_string(self.date_to)
        )
        Action = self.env['ir.actions.act_window'].sudo()
        action = Action.search([
            ('res_model', '=', 'account.move.line'),
            ('name', '=', key),
        ], limit=1)
        vals = {
            'name': key,
            'res_model': 'account.move.line',
            'view_mode': 'tree,form',
            'domain': repr(domain),
            'context': repr(context),
            'target': 'current',
        }
        if action:
            action.write(vals)
        else:
            action = Action.create(vals)

        # The visible browser title will still be Journal Items / the action name;
        # the important part is that action id has the exact selected-account domain.
        return '/web#action=%s&model=account.move.line&view_type=list&cids=%s' % (action.id, self.company_id.id)

    @api.depends('line_ids', 'line_ids.account_name', 'line_ids.final_balance', 'line_ids.line_type', 'line_ids.account_code', 'show_previous_year')
    def _compute_report_html(self):
        for rec in self:
            def amount_text(amount):
                return html.escape(rec._plain_amount(amount or 0.0))

            def amount_style(amount):
                return 'color:#d62727;' if (amount or 0.0) < 0 else 'color:#111111;'

            show_prev = bool(rec.show_previous_year)
            prev_from, prev_to = rec._get_previous_period_dates()
            current_label = str(rec.date_from.year if rec.date_from else '')
            previous_label = str(prev_from.year if prev_from else 'Previous Year')
            amount_width = 160 if show_prev else 190

            rows_html = []
            for item in rec._get_report_display_rows():
                kind = item.get('kind') or 'normal'
                label = item.get('label') or ''
                amount = item.get('amount')
                previous_amount = item.get('previous_amount')
                code = item.get('code') or ''
                display_label = ('%s - %s' % (code, label)) if code else label
                account_id = item.get('account_id') or False

                if kind in ('section', 'top_total'):
                    bg = '#d9d9d9'; weight = '700'; pad = '10px'; border = '0'
                elif kind == 'bold_grey':
                    bg = '#f2f2f2'; weight = '700'; pad = '8px 10px 8px 28px'; border = '0'
                elif kind == 'bold':
                    bg = '#ffffff'; weight = '700'; pad = '8px 10px 8px 28px'; border = '1px solid #e6e6e6'
                elif kind == 'account':
                    bg = '#ffffff'; weight = '400'; pad = '7px 10px 7px 52px'; border = '1px solid #eeeeee'
                elif kind == 'group':
                    bg = '#ffffff'; weight = '400'; pad = '8px 10px 8px 22px'; border = '1px solid #e6e6e6'; display_label = '▸ ' + display_label
                else:
                    bg = '#ffffff'; weight = '400'; pad = '8px 10px 8px 28px'; border = '1px solid #e6e6e6'

                if kind == 'account' and account_id:
                    gl_url = rec._get_general_ledger_url(account_id)
                    label_html = (
                        '<a href="%s" target="_self" title="Open General Ledger for this account and period" '
                        'style="text-decoration:none;color:#2b6cb0;font-weight:500;margin-right:7px;">▣</a>'
                        '<a href="%s" target="_self" title="Open General Ledger for this account and period" '
                        'style="text-decoration:none;color:#444444;">%s</a>'
                    ) % (html.escape(gl_url), html.escape(gl_url), html.escape(display_label))
                else:
                    label_html = html.escape(display_label)

                amt_html = '' if amount is False else amount_text(amount)
                prev_html = '' if previous_amount is False else amount_text(previous_amount)
                rows_html.append(
                    '<div style="display:flex;background:%s;font-weight:%s;border-bottom:%s;font-size:13px;">'
                    '<div style="flex:1;padding:%s;">%s</div>'
                    '<div style="width:%spx;padding:8px 10px;text-align:right;%s">%s</div>%s'
                    '</div>' % (
                        bg, weight, border, pad,
                        label_html,
                        amount_width,
                        '' if amount is False else amount_style(amount), amt_html,
                        ('<div style="width:%spx;padding:8px 10px;text-align:right;%s">%s</div>' % (amount_width, '' if previous_amount is False else amount_style(previous_amount), prev_html)) if show_prev else ''
                    )
                )

            header = (
                '<div style="display:flex;margin-bottom:8px;border-bottom:2px solid #7b8790;font-weight:700;font-size:13px;">'
                '<div style="flex:1;padding:8px 10px;">Description</div>'
                '<div style="width:%spx;padding:8px 10px;text-align:right;">%s</div>%s'
                '</div>'
            ) % (
                amount_width, html.escape(current_label),
                ('<div style="width:%spx;padding:8px 10px;text-align:right;margin-left:8px;">%s</div>' % (amount_width, html.escape(previous_label))) if show_prev else ''
            )
            rec.report_html = (
                '<div style="max-width:%spx;margin:18px auto 30px auto;background:#ffffff;border:1px solid #d5d5d5;border-radius:4px;padding:24px 24px 28px 24px;">'
                '%s'
                '<div style="width:100%%;color:#222222;">%s</div>'
                '<div style="margin-top:14px;font-size:11px;color:#666666;text-align:right;">From %s to %s%s</div>'
                '</div>'
            ) % (
                790 + (170 if show_prev else 0), header, ''.join(rows_html), html.escape(str(rec.date_from or '')), html.escape(str(rec.date_to or '')),
                (' | Previous: %s to %s' % (html.escape(str(prev_from or '')), html.escape(str(prev_to or '')))) if show_prev else ''
            )

    def action_export_xlsx(self):
        """Export Excel using the same Odoo-style Profit and Loss layout as the screen/PDF.

        This avoids the old wide spreadsheet format and keeps the report readable:
        company/date/user header at top, one centered report card, grey section
        rows, indented account rows, right aligned balance column, and negative
        values in red.
        """
        self.ensure_one()
        self.action_generate()
        try:
            import xlsxwriter
        except ImportError:
            raise UserError('Python package xlsxwriter is required to export Excel.')

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Profit and Loss')
        sheet.hide_gridlines(2)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(left=0.35, right=0.35, top=0.55, bottom=0.55)

        # Page / column setup.  The report card uses B:E, like the Odoo UI card.
        sheet.set_column('A:A', 3)
        sheet.set_column('B:B', 6)
        sheet.set_column('C:C', 44)
        sheet.set_column('D:D', 16)
        sheet.set_column('E:E', 18)
        sheet.set_column('F:F', 18 if self.show_previous_year else 3)
        sheet.set_column('G:G', 3)

        # Formats
        company_fmt = workbook.add_format({'bold': True, 'font_size': 12, 'align': 'left', 'valign': 'vcenter'})
        title_fmt = workbook.add_format({'bold': True, 'font_size': 16, 'align': 'center', 'valign': 'vcenter'})
        meta_label_fmt = workbook.add_format({'bold': True, 'bg_color': '#4D4D4D', 'font_color': '#FFFFFF', 'border': 1, 'align': 'left'})
        meta_value_fmt = workbook.add_format({'border': 1, 'align': 'left'})
        year_fmt = workbook.add_format({'border': 1, 'align': 'center', 'valign': 'vcenter'})
        balance_label_fmt = workbook.add_format({'align': 'center', 'font_size': 9, 'font_color': '#555555'})
        card_border_top = workbook.add_format({'top': 1, 'top_color': '#D9D9D9'})
        section_fmt = workbook.add_format({'bold': True, 'bg_color': '#D9D9D9', 'font_color': '#000000', 'border': 0, 'valign': 'vcenter'})
        section_amt_fmt = workbook.add_format({'bold': True, 'bg_color': '#D9D9D9', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        bold_fmt = workbook.add_format({'bold': True, 'bottom': 1, 'bottom_color': '#E6E6E6', 'valign': 'vcenter'})
        bold_amt_fmt = workbook.add_format({'bold': True, 'bottom': 1, 'bottom_color': '#E6E6E6', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        bold_amt_red_fmt = workbook.add_format({'bold': True, 'bottom': 1, 'bottom_color': '#E6E6E6', 'num_format': '#,##0.00', 'align': 'right', 'font_color': '#D62727', 'valign': 'vcenter'})
        grey_total_fmt = workbook.add_format({'bold': True, 'bg_color': '#F2F2F2', 'bottom': 1, 'bottom_color': '#E6E6E6', 'valign': 'vcenter'})
        grey_total_amt_fmt = workbook.add_format({'bold': True, 'bg_color': '#F2F2F2', 'bottom': 1, 'bottom_color': '#E6E6E6', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        grey_total_amt_red_fmt = workbook.add_format({'bold': True, 'bg_color': '#F2F2F2', 'bottom': 1, 'bottom_color': '#E6E6E6', 'num_format': '#,##0.00', 'align': 'right', 'font_color': '#D62727', 'valign': 'vcenter'})
        group_fmt = workbook.add_format({'bottom': 1, 'bottom_color': '#E6E6E6', 'font_color': '#333333', 'valign': 'vcenter'})
        group_amt_fmt = workbook.add_format({'bottom': 1, 'bottom_color': '#E6E6E6', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        group_amt_red_fmt = workbook.add_format({'bottom': 1, 'bottom_color': '#E6E6E6', 'num_format': '#,##0.00', 'align': 'right', 'font_color': '#D62727', 'valign': 'vcenter'})
        account_fmt = workbook.add_format({'bottom': 1, 'bottom_color': '#EEEEEE', 'font_color': '#555555', 'indent': 2, 'valign': 'vcenter'})
        account_amt_fmt = workbook.add_format({'bottom': 1, 'bottom_color': '#EEEEEE', 'font_color': '#555555', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        account_amt_red_fmt = workbook.add_format({'bottom': 1, 'bottom_color': '#EEEEEE', 'font_color': '#D62727', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        footer_fmt = workbook.add_format({'font_size': 9, 'font_color': '#777777', 'align': 'right'})

        # Header area with company logo.
        # In XLSX exports images are not rendered automatically from QWeb,
        # so the company logo must be decoded and inserted manually.
        sheet.set_row(1, 48)
        logo_binary = self.company_id.logo or self.company_id.logo_web
        if logo_binary:
            try:
                logo_stream = io.BytesIO(base64.b64decode(logo_binary))
                sheet.insert_image(
                    'B2',
                    'company_logo.png',
                    {
                        'image_data': logo_stream,
                        'x_scale': 0.32,
                        'y_scale': 0.32,
                        'x_offset': 2,
                        'y_offset': 2,
                    }
                )
                sheet.merge_range('C2:F2' if self.show_previous_year else 'C2:E2', self.company_id.name or '', company_fmt)
            except Exception:
                # Do not block the report if the logo binary is invalid.
                sheet.merge_range('B2:F2' if self.show_previous_year else 'B2:E2', self.company_id.name or '', company_fmt)
        else:
            sheet.merge_range('B2:F2' if self.show_previous_year else 'B2:E2', self.company_id.name or '', company_fmt)

        sheet.merge_range('B4:F4' if self.show_previous_year else 'B4:E4', 'Profit and Loss', title_fmt)
        sheet.write('B6', 'Date From', meta_label_fmt)
        sheet.write('C6', str(self.date_from or ''), meta_value_fmt)
        sheet.write('D6', 'User ID', meta_label_fmt)
        sheet.write('E6', self.env.user.login or '', meta_value_fmt)
        sheet.write('B7', 'Date To', meta_label_fmt)
        sheet.write('C7', str(self.date_to or ''), meta_value_fmt)
        sheet.write('D7', 'User Name', meta_label_fmt)
        sheet.write('E7', self.env.user.name or '', meta_value_fmt)

        # Report card header
        row = 9
        prev_from, prev_to = self._get_previous_period_dates()
        previous_year_label = str(prev_from.year if prev_from else 'Previous Year')
        sheet.merge_range(row, 1, row, 3, str(self.date_from.year if self.date_from else ''), year_fmt)
        sheet.write_blank(row, 4, None, year_fmt)
        if self.show_previous_year:
            sheet.write(row, 5, previous_year_label, year_fmt)
        row += 1
        sheet.merge_range(row, 1, row, 3, 'Balance', balance_label_fmt)
        sheet.write_blank(row, 4, None, balance_label_fmt)
        if self.show_previous_year:
            sheet.write(row, 5, 'Previous Year', balance_label_fmt)
        row += 1
        for col in range(1, 6 if self.show_previous_year else 5):
            sheet.write_blank(row, col, None, card_border_top)
        row += 1

        def amount_format(kind, amount):
            negative = (amount or 0.0) < 0
            if kind in ('section', 'top_total'):
                return section_amt_fmt if not negative else workbook.add_format({'bold': True, 'bg_color': '#D9D9D9', 'num_format': '#,##0.00', 'align': 'right', 'font_color': '#D62727', 'valign': 'vcenter'})
            if kind == 'bold_grey':
                return grey_total_amt_red_fmt if negative else grey_total_amt_fmt
            if kind == 'account':
                return account_amt_red_fmt if negative else account_amt_fmt
            if kind == 'group':
                return group_amt_red_fmt if negative else group_amt_fmt
            return bold_amt_red_fmt if negative else bold_amt_fmt

        for item in self._get_report_display_rows():
            kind = item.get('kind') or 'normal'
            label = item.get('label') or ''
            amount = item.get('amount')
            previous_amount = item.get('previous_amount')
            code = item.get('code') or ''
            display_label = ('%s - %s' % (code, label)) if code else label

            if kind in ('section', 'top_total'):
                label_fmt = section_fmt
                amt_fmt = amount_format(kind, amount)
            elif kind == 'bold_grey':
                label_fmt = grey_total_fmt
                amt_fmt = amount_format(kind, amount)
            elif kind == 'account':
                label_fmt = account_fmt
                amt_fmt = amount_format(kind, amount)
            elif kind == 'group':
                label_fmt = group_fmt
                amt_fmt = amount_format(kind, amount)
                display_label = '▸ ' + display_label
            else:
                label_fmt = bold_fmt
                amt_fmt = amount_format(kind, amount)

            if kind in ('section', 'top_total'):
                sheet.set_row(row, 22)
            sheet.merge_range(row, 1, row, 3, display_label, label_fmt)
            if amount is False:
                sheet.write_blank(row, 4, None, amt_fmt)
            else:
                sheet.write_number(row, 4, amount or 0.0, amt_fmt)
            if self.show_previous_year:
                if previous_amount is False:
                    sheet.write_blank(row, 5, None, amount_format(kind, 0.0))
                else:
                    sheet.write_number(row, 5, previous_amount or 0.0, amount_format(kind, previous_amount))
            row += 1

        row += 1
        sheet.merge_range(row, 1, row, 5 if self.show_previous_year else 4, 'From %s to %s' % (self.date_from or '', self.date_to or ''), footer_fmt)

        # Print settings
        sheet.repeat_rows(0, 10)
        sheet.freeze_panes(11, 0)
        sheet.set_footer('&CProfit and Loss')

        workbook.close()
        output.seek(0)
        attachment = self.env['ir.attachment'].create({
            'name': 'Profit and Loss - %s - %s.xlsx' % (self.date_from, self.date_to),
            'type': 'binary',
            'datas': base64.b64encode(output.read()),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id, 'target': 'self'}
