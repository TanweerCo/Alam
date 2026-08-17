# -*- coding: utf-8 -*-
import logging
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from html import escape
from io import BytesIO
import base64

_logger = logging.getLogger(__name__)

try:
    import xlsxwriter
except Exception:
    xlsxwriter = None


class ExactBalanceSheetReport(models.TransientModel):
    _name = 'exact.balance.sheet.report'
    _description = 'Exact Balance Sheet Report'

    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)
    date_from = fields.Date(string='Date From')
    date_to = fields.Date(string='Date To', default=fields.Date.context_today, required=True)
    previous_year = fields.Boolean(string='Previous Year')
    line_ids = fields.One2many('exact.balance.sheet.report.line', 'wizard_id', string='Report Lines')
    preview_html = fields.Html(string='Report Preview', readonly=True, sanitize=False)

    def action_reset(self):
        self.ensure_one()
        self.write({
            'date_from': False,
            'date_to': fields.Date.context_today(self),
            'previous_year': False,
            'line_ids': [(5, 0, 0)],
            'preview_html': False,
        })
        return self._reload_view()

    @api.onchange('date_from', 'date_to', 'previous_year')
    def _onchange_refresh_preview(self):
        """Refresh the preview immediately when Previous Year (or a date) changes.

        This rebuilds the in-memory preview so the Previous Year column appears
        the moment the box is ticked, without forcing the user to press Search.

        Errors are logged (not silently swallowed) so a genuine problem is
        visible in the server log; the Search button remains the authoritative
        path that raises user-facing validation errors.
        """
        for wizard in self:
            if not wizard.date_to:
                continue
            show_previous_year = bool(wizard.previous_year)
            try:
                commands = wizard._prepare_report_line_commands()
                wizard.line_ids = commands
                wizard.preview_html = wizard._render_preview_html(
                    show_previous_year=show_previous_year
                )
            except UserError:
                # Date validation etc. — let Search surface it; don't block typing.
                pass
            except Exception:
                _logger.exception('Balance Sheet preview refresh failed during onchange')

    def _same_date_previous_year(self, date_value):
        if not date_value:
            return False
        try:
            return date_value.replace(year=date_value.year - 1)
        except ValueError:
            return date_value.replace(year=date_value.year - 1, day=28)

    def action_search(self):
        self.ensure_one()

        # Read the saved Previous Year flag fresh from the database. The web
        # client saves the form (including the checkbox) before calling this
        # method, but `self`'s in-memory cache can still hold the old value.
        # Invalidating first guarantees we honour what the user actually saved,
        # which is why the Previous Year column previously failed to appear.
        self.invalidate_recordset(['previous_year', 'date_from', 'date_to', 'line_ids', 'preview_html'])
        show_previous_year = bool(self.previous_year)

        commands = self._prepare_report_line_commands()
        self.write({'line_ids': commands})

        # Persist line changes to the DB and drop cached values so the preview
        # is rendered from committed data.
        self.env.cr.flush()
        self.invalidate_recordset(['line_ids', 'previous_year', 'preview_html'])
        fresh = self.browse(self.id)
        preview_html = fresh._render_preview_html(show_previous_year=show_previous_year)
        fresh.write({'preview_html': preview_html})
        return fresh._reload_view()

    def _prepare_report_line_commands(self):
        self.ensure_one()
        if not self.date_to:
            raise UserError(_('Please select Date To.'))
        if self.date_from and self.date_from > self.date_to:
            raise UserError(_('Date From cannot be greater than Date To.'))

        currency = self.company_id.currency_id
        commands = [(5, 0, 0)]
        seq = 1

        def add(name, amount=0.0, previous_year_amount=0.0, level=0, line_type='line', account=False):
            nonlocal seq
            commands.append((0, 0, {
                'sequence': seq,
                'name': name,
                'amount': currency.round(amount or 0.0),
                'previous_year_amount': currency.round(previous_year_amount or 0.0),
                'level': level,
                'line_type': line_type,
                'account_id': account.id if account else False,
            }))
            seq += 1

        def add_group(title, items, level=1):
            total = currency.round(sum(x['amount'] for x in items))
            previous_total = currency.round(sum(x.get('previous_year_amount', 0.0) for x in items))
            add(title, total, previous_total, level, 'subsection')
            for item in items:
                acc = item['account']
                label = '%s %s' % (acc.code or '', acc.name or '')
                add(label.strip(), item['amount'], item.get('previous_year_amount', 0.0), level + 1, 'line', acc)
            add('Total %s' % title, total, previous_total, level, 'subtotal')
            return total, previous_total

        all_accounts = self.env['account.account'].search([
            ('company_id', '=', self.company_id.id),
            ('deprecated', '=', False),
        ], order='code, name')

        # Balance Sheet is always as-of Date To.
        current_balance_by_account = self._get_balances(all_accounts, self.date_to)

        previous_date_to = self._same_date_previous_year(self.date_to) if self.previous_year else False
        previous_balance_by_account = {}
        if previous_date_to:
            previous_balance_by_account = self._get_balances(all_accounts, previous_date_to)

        def is_nonzero(amount):
            return not currency.is_zero(amount)

        def account_items(account_types, natural_sign='debit', used_ids=None, include=None, exclude=None):
            used_ids = used_ids if used_ids is not None else set()
            include = [x.lower() for x in (include or [])]
            exclude = [x.lower() for x in (exclude or [])]
            items = []
            for acc in all_accounts.filtered(lambda a: a.account_type in account_types):
                if acc.id in used_ids:
                    continue
                text = '%s %s' % ((acc.code or '').lower(), (acc.name or '').lower())
                if include and not any(k in text for k in include):
                    continue
                if exclude and any(k in text for k in exclude):
                    continue

                current_raw = current_balance_by_account.get(acc.id, 0.0)
                previous_raw = previous_balance_by_account.get(acc.id, 0.0)

                amount = current_raw if natural_sign == 'debit' else -current_raw
                previous_amount = previous_raw if natural_sign == 'debit' else -previous_raw
                amount = currency.round(amount)
                previous_amount = currency.round(previous_amount)

                if is_nonzero(amount) or (self.previous_year and is_nonzero(previous_amount)):
                    items.append({
                        'account': acc,
                        'amount': amount,
                        'previous_year_amount': previous_amount,
                    })
                    used_ids.add(acc.id)
            return items

        add('ASSETS', 0.0, 0.0, 0, 'section')
        used_asset_ids = set()

        petty_cash = account_items(['asset_cash'], 'debit', used_asset_ids, include=['petty'])
        bank = account_items(['asset_cash'], 'debit', used_asset_ids, include=['bank'])
        cash = account_items(['asset_cash'], 'debit', used_asset_ids, include=['cash'], exclude=['petty', 'bank'])
        other_cash_bank = account_items(['asset_cash'], 'debit', used_asset_ids)
        current_assets = account_items(['asset_current', 'asset_receivable', 'asset_prepayments'], 'debit', used_asset_ids)
        fixed_assets = account_items(['asset_fixed', 'asset_non_current'], 'debit', used_asset_ids)
        other_assets = account_items(['asset_cash', 'asset_current', 'asset_receivable', 'asset_prepayments', 'asset_fixed', 'asset_non_current'], 'debit', used_asset_ids)

        total_assets = 0.0
        previous_total_assets = 0.0
        for group_title, group_items in [
            ('Cash', cash),
            ('Petty Cash', petty_cash),
            ('Bank', bank),
            ('Other Cash / Bank', other_cash_bank),
            ('Current Assets', current_assets),
            ('Fixed Assets', fixed_assets),
        ]:
            current_total, previous_total = add_group(group_title, group_items)
            total_assets += current_total
            previous_total_assets += previous_total
        if other_assets:
            current_total, previous_total = add_group('Other Assets', other_assets)
            total_assets += current_total
            previous_total_assets += previous_total

        total_assets = currency.round(total_assets)
        previous_total_assets = currency.round(previous_total_assets)
        add('Total Assets', total_assets, previous_total_assets, 0, 'total')

        add('LIABILITY AND EQUITY', 0.0, 0.0, 0, 'section')
        used_lie_ids = set()

        current_liability = account_items(['liability_current', 'liability_payable', 'liability_credit_card'], 'credit', used_lie_ids)
        non_current_liability = account_items(['liability_non_current'], 'credit', used_lie_ids)
        equity = account_items(['equity', 'equity_unaffected'], 'credit', used_lie_ids)

        total_current_liability, previous_total_current_liability = add_group('Current Liability', current_liability)
        total_non_current_liability, previous_total_non_current_liability = add_group('Non Current Liability', non_current_liability)
        total_equity_accounts, previous_total_equity_accounts = add_group('Equity', equity)

        current_year_earnings = currency.round(total_assets - total_current_liability - total_non_current_liability - total_equity_accounts)
        previous_year_earnings = currency.round(previous_total_assets - previous_total_current_liability - previous_total_non_current_liability - previous_total_equity_accounts)
        if is_nonzero(current_year_earnings) or (self.previous_year and is_nonzero(previous_year_earnings)):
            add('Current Year Earnings / Retained Profit', current_year_earnings, previous_year_earnings, 1, 'subtotal')

        total_equity = currency.round(total_equity_accounts + current_year_earnings)
        previous_total_equity = currency.round(previous_total_equity_accounts + previous_year_earnings)
        add('Total Equity', total_equity, previous_total_equity, 1, 'subtotal')

        total_liability_equity = currency.round(total_current_liability + total_non_current_liability + total_equity)
        previous_total_liability_equity = currency.round(previous_total_current_liability + previous_total_non_current_liability + previous_total_equity)
        add('Total Liability And Equity', total_liability_equity, previous_total_liability_equity, 0, 'total')
        return commands

    def action_print_pdf(self):
        self.ensure_one()
        # Always rebuild before printing so the PDF uses the current checkbox/date values.
        self.action_search()
        return self.env.ref('financial_reports.action_report_exact_balance_sheet_pdf').report_action(self)

    def action_export_excel(self):
        self.ensure_one()
        if xlsxwriter is None:
            raise UserError(_('xlsxwriter library is required to export Excel.'))

        self.invalidate_recordset(['previous_year', 'date_from', 'date_to'])
        show_previous_year = bool(self.previous_year)

        commands = self._prepare_report_line_commands()
        self.write({'line_ids': commands})
        self.env.cr.flush()
        self.env.invalidate_all()

        export_lines = self.env['exact.balance.sheet.report.line'].search(
            [('wizard_id', '=', self.id)], order='sequence, id'
        )

        previous_date_to = self._same_date_previous_year(self.date_to) if show_previous_year else False

        output = BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Balance Sheet')

        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(0.25, 0.25, 0.35, 0.35)

        title_fmt = workbook.add_format({'bold': True, 'font_size': 14, 'align': 'center', 'valign': 'vcenter'})
        subtitle_fmt = workbook.add_format({'bold': True, 'font_size': 11, 'align': 'center', 'valign': 'vcenter'})
        info_fmt = workbook.add_format({'bold': True, 'font_size': 10, 'align': 'right', 'valign': 'vcenter'})
        header_fmt = workbook.add_format({'bold': True, 'align': 'center', 'valign': 'vcenter', 'border': 1, 'bg_color': '#FFFFFF'})
        section_fmt = workbook.add_format({'bold': True, 'align': 'left', 'valign': 'vcenter', 'border': 1, 'bg_color': '#D9D9D9'})
        subsection_fmt = workbook.add_format({'bold': True, 'align': 'left', 'valign': 'vcenter', 'border': 1, 'bg_color': '#F4F4F4'})
        sl_fmt = workbook.add_format({'align': 'center', 'valign': 'vcenter', 'border': 1})
        text_fmt = workbook.add_format({'align': 'left', 'valign': 'vcenter', 'border': 1})
        account_fmt = workbook.add_format({'align': 'left', 'valign': 'vcenter', 'border': 1, 'font_color': '#4B6475'})
        amount_fmt = workbook.add_format({'align': 'right', 'valign': 'vcenter', 'border': 1, 'num_format': '#,##0.00'})
        amount_bold_fmt = workbook.add_format({'bold': True, 'align': 'right', 'valign': 'vcenter', 'border': 1, 'bg_color': '#EAF2F8', 'num_format': '#,##0.00'})
        total_text_fmt = workbook.add_format({'bold': True, 'align': 'left', 'valign': 'vcenter', 'border': 1, 'bg_color': '#EAF2F8'})
        total_blank_fmt = workbook.add_format({'border': 1, 'bg_color': '#EAF2F8'})

        last_col = 3 if show_previous_year else 2
        sheet.set_column('A:A', 8)
        sheet.set_column('B:B', 58)
        sheet.set_column('C:D', 22)

        if self.company_id.logo:
            try:
                logo_data = base64.b64decode(self.company_id.logo)
                sheet.insert_image('A1', 'company_logo.png', {
                    'image_data': BytesIO(logo_data),
                    'x_scale': 0.35,
                    'y_scale': 0.35,
                    'x_offset': 2,
                    'y_offset': 2,
                })
            except Exception:
                pass

        sheet.merge_range(0, 1, 0, last_col, self.company_id.name or '', title_fmt)
        sheet.merge_range(1, 1, 1, last_col, 'Balance Sheet', title_fmt)
        sheet.merge_range(
            2, 1, 2, last_col,
            '%s through %s' % (
                self.date_from.strftime('%Y-%m-%d') if self.date_from else '',
                self.date_to.strftime('%Y-%m-%d') if self.date_to else '',
            ),
            subtitle_fmt
        )
        sheet.write(3, last_col - 1, 'User:', info_fmt)
        sheet.write(3, last_col, self.env.user.name or '', info_fmt)

        row = 5
        sheet.write(row, 0, 'Sl No', header_fmt)
        sheet.write(row, 1, 'Description', header_fmt)
        sheet.write(row, 2, self.date_to.strftime('%Y-%m-%d') if self.date_to else 'Balance', header_fmt)
        if show_previous_year:
            sheet.write(row, 3, previous_date_to.strftime('%Y-%m-%d') if previous_date_to else 'Previous Year', header_fmt)
        sheet.freeze_panes(row + 1, 0)
        row += 1

        serial = 1
        for line in export_lines:
            line_type = line.line_type or 'line'
            label = (line.name or '').strip()
            indent = '    ' * (line.level or 0)
            name = indent + label

            if line_type == 'section':
                sheet.merge_range(row, 0, row, last_col, '▼ ' + label, section_fmt)
            elif line_type == 'subsection':
                sheet.merge_range(row, 0, row, last_col, '▼ ' + name, subsection_fmt)
            elif line_type in ('subtotal', 'total'):
                sheet.write(row, 0, '', total_blank_fmt)
                sheet.write(row, 1, name, total_text_fmt)
                sheet.write_number(row, 2, line.amount or 0.0, amount_bold_fmt)
                if show_previous_year:
                    sheet.write_number(row, 3, line.previous_year_amount or 0.0, amount_bold_fmt)
            else:
                if (
                    not label
                    and not line.amount
                    and not line.previous_year_amount
                ):
                    continue
                if line.account_id:
                    sheet.write(row, 0, serial, sl_fmt)
                    serial += 1
                    fmt = account_fmt
                else:
                    sheet.write(row, 0, '', sl_fmt)
                    fmt = text_fmt
                sheet.write(row, 1, name, fmt)
                sheet.write_number(row, 2, line.amount or 0.0, amount_fmt)
                if show_previous_year:
                    sheet.write_number(row, 3, line.previous_year_amount or 0.0, amount_fmt)
            row += 1

        workbook.close()
        output.seek(0)
        attachment = self.env['ir.attachment'].create({
            'name': 'Balance Sheet.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(output.read()),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }

    def _format_amount(self, amount):
        currency = self.company_id.currency_id
        symbol = currency.symbol or ''
        formatted = '{:,.2f}'.format(amount or 0.0)
        if currency.position == 'before':
            return ('%s %s' % (symbol, formatted)).strip()
        return ('%s %s' % (formatted, symbol)).strip()

    def _render_preview_html(self, show_previous_year=None):
        self.ensure_one()
        if show_previous_year is None:
            show_previous_year = bool(self.previous_year)
        else:
            show_previous_year = bool(show_previous_year)

        previous_date_to = self._same_date_previous_year(self.date_to) if show_previous_year else False
        date_from = self.date_from.strftime('%Y-%m-%d') if self.date_from else ''
        date_to = self.date_to.strftime('%Y-%m-%d') if self.date_to else ''
        current_header = self.date_to.strftime('%Y-%m-%d') if self.date_to else 'Balance'
        previous_header = previous_date_to.strftime('%Y-%m-%d') if previous_date_to else 'Previous Year'
        colspan = 4 if show_previous_year else 3

        def amount_text(amount):
            return escape(self._format_amount(amount))

        def amount_td(amount, bold=False):
            cls = 'fw-bold' if bold else ''
            if (amount or 0.0) < 0:
                cls += ' bs-negative'
            return '<td class="text-end %s">%s</td>' % (cls, amount_text(amount))

        def toggle_onclick(row_class, arrow_id):
            return (
                "var rows=document.getElementsByClassName('%s');"
                "if(rows.length){"
                "var show=rows[0].style.display==='none';"
                "for(var i=0;i<rows.length;i++){rows[i].style.display=show?'':'none';}"
                "var a=document.getElementById('%s');"
                "if(a){a.textContent=show?'▼':'▶';}"
                "}"
            ) % (row_class, arrow_id)

        def section_row(title, key, level=0):
            row_class = 'bs_group_%s' % key
            arrow_id = 'bs_arrow_%s' % key
            style = 'background:#d9d9d9;' if level == 0 else 'background:#f4f4f4;'
            padding = 0 if level == 0 else 25
            return ("""
                <tr style="%s cursor:pointer;" onclick="%s">
                    <td colspan="%s" style="padding-left:%spx;">
                        <strong><span id="%s">▼</span> %s</strong>
                    </td>
                </tr>
            """ % (style, toggle_onclick(row_class, arrow_id), colspan, padding, arrow_id, escape(title))), row_class

        rows = []
        report_lines = self.env['exact.balance.sheet.report.line'].search(
            [('wizard_id', '=', self.id)], order='sequence, id'
        )

        current_classes = []
        serial = 1
        group_index = 0

        for line in report_lines:
            line_type = line.line_type or 'line'
            name = line.name or ''

            if line_type == 'section':
                group_index += 1
                row_html, group_class = section_row(name, group_index, 0)
                rows.append(row_html)
                current_classes = [group_class]
                serial = 1
                continue

            if line_type == 'subsection':
                group_index += 1
                row_html, group_class = section_row(name, group_index, 1)
                rows.append(row_html.replace('<tr ', '<tr class="%s" ' % ' '.join(current_classes), 1))
                current_classes = current_classes[:1] + [group_class]
                continue

            row_class = ' '.join(current_classes)
            previous_td = amount_td(line.previous_year_amount, line_type in ('subtotal', 'total')) if show_previous_year else ''
            indent = 25 + (18 * (line.level or 0))

            if line_type in ('subtotal', 'total'):
                rows.append("""
                    <tr class="%s" style="background:#eaf2f8;">
                        <td></td>
                        <td style="padding-left:%spx;"><strong>%s</strong></td>
                        %s
                        %s
                    </tr>
                """ % (
                    row_class,
                    indent,
                    escape(name),
                    amount_td(line.amount, True),
                    previous_td,
                ))
                continue

            icon = '<span style="font-size:10px;color:#5590b5;margin-right:6px;">■</span> ' if line.account_id else ''
            sl_no = serial if line.account_id else ''
            if line.account_id:
                serial += 1

            rows.append("""
                <tr class="%s">
                    <td class="text-center">%s</td>
                    <td style="padding-left:%spx;color:#4b6475;">%s%s</td>
                    %s
                    %s
                </tr>
            """ % (
                row_class,
                sl_no,
                indent,
                icon,
                escape(name),
                amount_td(line.amount),
                previous_td,
            ))

        if not rows:
            rows.append('<tr><td colspan="%s" style="text-align:center;color:#777;padding:25px;">Click Search to load the report.</td></tr>' % colspan)

        previous_th = ''
        if show_previous_year:
            previous_th = '<th class="text-end">%s</th>' % escape(previous_header)

        return """
        <div class="o_qb_bs_report p-3">
            <style>
                .o_qb_bs_report{font-family:inherit;color:#444;}
                .o_qb_bs_report table{max-width:900px;margin:auto;width:100%%;font-size:13px;}
                .o_qb_bs_report th{border-bottom:1px solid #ddd;padding:8px 10px;font-weight:600;}
                .o_qb_bs_report td{border-bottom:1px solid #e5e5e5;padding:8px 10px;vertical-align:middle;}
                .o_qb_bs_report .text-end{text-align:right;white-space:nowrap;}
                .o_qb_bs_report .text-center{text-align:center;}
                .bs-negative{color:#cc3333;}
            </style>
            <div style="max-width:900px;margin:auto;margin-bottom:16px;">
                <div class="row align-items-center">
                    <div class="col-3">
                        <img src="/web/image/res.company/%s/logo" style="max-height:70px;max-width:160px;"/>
                    </div>
                    <div class="col-6 text-center">
                        <h3 style="font-size:18px;font-weight:600;margin:0 0 4px 0;">%s</h3>
                        <h4 style="font-size:16px;font-weight:600;margin:0 0 4px 0;">Balance Sheet</h4>
                        <h5 style="font-size:13px;font-weight:500;margin:0;">%s through %s</h5>
                    </div>
                    <div class="col-3 text-end">
                        <div><strong>User:</strong> %s</div>
                    </div>
                </div>
            </div>
            <table class="table table-sm">
                <thead>
                    <tr>
                        <th style="width:70px;">Sl No</th>
                        <th>Description</th>
                        <th class="text-end">%s</th>
                        %s
                    </tr>
                </thead>
                <tbody>%s</tbody>
            </table>
        </div>
        """ % (
            self.company_id.id,
            escape(self.company_id.name or ''),
            escape(date_from),
            escape(date_to),
            escape(self.env.user.name or ''),
            escape(current_header),
            previous_th,
            ''.join(rows),
        )

    def _get_balances(self, accounts, date_to=None):
        if not accounts or not date_to:
            return {}
        domain = [
            ('account_id', 'in', accounts.ids),
            ('company_id', '=', self.company_id.id),
            ('move_id.state', '=', 'posted'),
            ('date', '<=', date_to),
        ]
        groups = self.env['account.move.line'].read_group(
            domain,
            ['account_id', 'debit:sum', 'credit:sum'],
            ['account_id'],
            lazy=False,
        )
        balances = {}
        for group in groups:
            account_id = group.get('account_id') and group['account_id'][0]
            debit = group.get('debit', 0.0) or 0.0
            credit = group.get('credit', 0.0) or 0.0
            balances[account_id] = self.company_id.currency_id.round(debit - credit)
        return balances

    def _reload_view(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Balance Sheet',
            'res_model': self._name,
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'current',
        }


class ExactBalanceSheetReportLine(models.TransientModel):
    _name = 'exact.balance.sheet.report.line'
    _description = 'Exact Balance Sheet Report Line'
    _order = 'sequence, id'

    def init(self):
        """Schema safety for existing databases.

        Some databases may already have the transient table created before
        the Previous Year feature was added. During a normal module upgrade,
        Odoo creates the column automatically. This guard prevents the
        RPC error `column previous_year_amount does not exist` if the table
        exists but the column was not created yet.
        """
        self.env.cr.execute("""
            ALTER TABLE IF EXISTS exact_balance_sheet_report_line
            ADD COLUMN IF NOT EXISTS previous_year_amount numeric
        """)

    wizard_id = fields.Many2one('exact.balance.sheet.report', ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Description')
    account_id = fields.Many2one('account.account', string='Account')
    company_currency_id = fields.Many2one('res.currency', related='wizard_id.company_id.currency_id', readonly=True, store=False)
    amount = fields.Monetary(string='Amount', currency_field='company_currency_id')
    previous_year_amount = fields.Monetary(string='Previous Year Amount', currency_field='company_currency_id')
    level = fields.Integer(default=0)
    line_type = fields.Selection([
        ('section', 'Section'),
        ('subsection', 'Subsection'),
        ('line', 'Line'),
        ('subtotal', 'Subtotal'),
        ('total', 'Total'),
    ], default='line')
