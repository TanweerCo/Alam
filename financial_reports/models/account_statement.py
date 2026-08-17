# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.tools import image_data_uri
import base64
import html
import io
import xlsxwriter


class AccountStatementReport(models.TransientModel):
    _name = "account.statement.report"
    _description = "Account Statement Report"

    account_filter = fields.Selection(
        [
            ("all", "All Accounts"),
            ("selected", "Selected Accounts"),
        ],
        string="Accounts",
        default="all",
        required=True,
    )
    account_ids = fields.Many2many(
        "account.account",
        string="Choose Accounts",
        domain=[("deprecated", "=", False)],
    )
    date_from = fields.Date(string="Date From", required=True)
    date_to = fields.Date(string="Date To", required=True)

    preview_html = fields.Html(string="Preview", readonly=True, sanitize=False)
    excel_file = fields.Binary(string="Excel File", readonly=True)
    excel_filename = fields.Char(string="Excel Filename", readonly=True)

    @api.onchange("account_filter")
    def _onchange_account_filter(self):
        if self.account_filter == "all":
            self.account_ids = [(5, 0, 0)]

    def _safe(self, value):
        return html.escape(str(value or ""))

    def _money(self, value):
        return "{:,.2f}".format(value or 0.0)

    def _company_logo_uri(self):
        self.ensure_one()
        company = self.env.company
        if company.logo:
            return image_data_uri(company.logo)
        return ""

    def _get_accounts(self):
        self.ensure_one()
        Account = self.env["account.account"]
        if self.account_filter == "selected":
            return self.account_ids.sorted(lambda a: (a.code or "", a.name or ""))
        return Account.search([("deprecated", "=", False)], order="code, name")

    def _domain(self):
        self.ensure_one()
        domain = [
            ("parent_state", "=", "posted"),
            ("date", ">=", self.date_from),
            ("date", "<=", self.date_to),
        ]
        accounts = self._get_accounts()
        if accounts:
            domain.append(("account_id", "in", accounts.ids))
        else:
            domain.append(("id", "=", 0))
        return domain

    def _get_lines(self):
        self.ensure_one()
        return self.env["account.move.line"].search(
            self._domain(),
            order="account_id, date, move_name, id",
        )

    def _prepare_data(self, include_journals=True, line_limit_per_account=None):
        """Prepare report data without loading all account.move.line records in memory.

        Previous code searched all move lines for the whole period and then used
        recordset.filtered() for every account. For a full year this can load a huge
        number of account.move.line records into Odoo cache and cause MemoryError.

        This version uses SQL and fetches only the required columns.
        """
        self.ensure_one()

        company_ids = self.env.companies.ids or [self.env.company.id]
        selected_accounts = self._get_accounts()

        params = [self.date_from, self.date_to, tuple(company_ids)]
        where_parts = [
            "aml.parent_state = 'posted'",
            "aml.date >= %s",
            "aml.date <= %s",
            "aml.company_id IN %s",
        ]

        if self.account_filter == "selected":
            if not selected_accounts:
                return [], {"debit": 0.0, "credit": 0.0, "balance": 0.0}
            where_parts.append("aml.account_id IN %s")
            params.append(tuple(selected_accounts.ids))

        where_clause = " AND ".join(where_parts)

        # Get only accounts having journal items for All Accounts mode.
        # For Selected Accounts mode, later we keep selected accounts even if no lines.
        user_lang = self.env.user.lang or 'en_US'

        self.env.cr.execute(f"""
            SELECT
                aa.id AS account_id,
                aa.code AS account_number,
                COALESCE(aa.name->>%s, aa.name->>'en_US', aa.name::text) AS account_name,
                COALESCE(SUM(aml.debit), 0.0) AS debit,
                COALESCE(SUM(aml.credit), 0.0) AS credit,
                COALESCE(SUM(aml.debit - aml.credit), 0.0) AS balance
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE {where_clause}
            GROUP BY aa.id, aa.code, aa.name
            ORDER BY aa.code, aa.name
        """, [user_lang] + params)
        summary_rows = self.env.cr.fetchall()

        # Opening balance: all posted journal items before Date From.
        opening_params = [self.date_from, tuple(company_ids)]
        opening_where_parts = [
            "aml.parent_state = 'posted'",
            "aml.date < %s",
            "aml.company_id IN %s",
        ]
        if self.account_filter == "selected":
            opening_where_parts.append("aml.account_id IN %s")
            opening_params.append(tuple(selected_accounts.ids))

        opening_where_clause = " AND ".join(opening_where_parts)
        self.env.cr.execute(f"""
            SELECT
                aml.account_id,
                COALESCE(SUM(aml.debit - aml.credit), 0.0) AS opening_balance
            FROM account_move_line aml
            WHERE {opening_where_clause}
            GROUP BY aml.account_id
        """, opening_params)
        opening_balances = dict(self.env.cr.fetchall())

        summary_by_account = {row[0]: {
            "account_id": row[0],
            "account_number": row[1] or "",
            "account_name": row[2] or "",
            "debit": row[3] or 0.0,
            "credit": row[4] or 0.0,
            "balance": row[5] or 0.0,
        } for row in summary_rows}

        if self.account_filter == "selected":
            account_rows = []
            for account in selected_accounts.sorted(lambda a: (a.code or "", a.name or "")):
                vals = summary_by_account.get(account.id, {
                    "account_id": account.id,
                    "account_number": account.code or "",
                    "account_name": account.name or "",
                    "debit": 0.0,
                    "credit": 0.0,
                    "balance": 0.0,
                })
                account_rows.append(vals)
        else:
            # In All Accounts mode include accounts that have either period movement
            # or opening balance. Otherwise an account with only opening balance
            # disappears from the statement.
            account_ids = set(summary_by_account.keys()) | set(opening_balances.keys())
            if account_ids:
                accounts = self.env["account.account"].browse(account_ids).sorted(lambda a: (a.code or "", a.name or ""))
                account_rows = []
                for account in accounts:
                    vals = summary_by_account.get(account.id, {
                        "account_id": account.id,
                        "account_number": account.code or "",
                        "account_name": account.name or "",
                        "debit": 0.0,
                        "credit": 0.0,
                        "balance": 0.0,
                    })
                    account_rows.append(vals)
            else:
                account_rows = []

        grouped = []
        grand_debit = 0.0
        grand_credit = 0.0
        grand_balance = 0.0

        line_sql_base = f"""
            SELECT
                aml.date,
                COALESCE(aj.name->>%s, aj.name->>'en_US', aj.name::text, '') AS journal,
                COALESCE(am.name, aml.move_name, '') AS entry,
                COALESCE(rp.name, '') AS partner,
                COALESCE(aml.name, '') AS label,
                COALESCE(aml.debit, 0.0) AS debit,
                COALESCE(aml.credit, 0.0) AS credit
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            LEFT JOIN account_journal aj ON aj.id = aml.journal_id
            LEFT JOIN res_partner rp ON rp.id = aml.partner_id
            WHERE {where_clause} AND aml.account_id = %s
            ORDER BY aml.date, am.name, aml.id
        """
        if line_limit_per_account:
            line_sql_base += " LIMIT %s"

        for account_vals in account_rows:
            account_id = account_vals["account_id"]
            journal_rows = []

            # Important: preview must stay lightweight. If we include every journal
            # line inside preview_html, Odoo sends a huge JSON response and can raise
            # MemoryError for full-year reports. Details are loaded for PDF/Excel only.
            if include_journals:
                line_params = [user_lang] + list(params) + [account_id]
                if line_limit_per_account:
                    line_params.append(line_limit_per_account)
                self.env.cr.execute(line_sql_base, line_params)

                running_balance = opening_balances.get(account_id, 0.0)
                for journal_serial, row in enumerate(self.env.cr.fetchall(), start=1):
                    debit = row[5] or 0.0
                    credit = row[6] or 0.0
                    running_balance += debit - credit
                    journal_rows.append({
                        "serial": journal_serial,
                        "date": row[0],
                        "journal": row[1] or "",
                        "entry": row[2] or "",
                        "partner": row[3] or "",
                        "label": row[4] or "",
                        "debit": debit,
                        "credit": credit,
                        "balance": running_balance,
                    })

            opening_balance = opening_balances.get(account_id, 0.0)
            total_debit = account_vals["debit"]
            total_credit = account_vals["credit"]
            account_balance = opening_balance + total_debit - total_credit

            grand_debit += total_debit
            grand_credit += total_credit
            grand_balance += account_balance

            grouped.append({
                "serial": len(grouped) + 1,
                "account_id": account_id,
                "account_number": account_vals["account_number"],
                "account_name": account_vals["account_name"],
                "opening_balance": opening_balance,
                "debit": total_debit,
                "credit": total_credit,
                "balance": account_balance,
                "journals": journal_rows,
            })

        totals = {
            "opening_balance": sum(opening_balances.get(account_vals["account_id"], 0.0) for account_vals in account_rows),
            "debit": grand_debit,
            "credit": grand_credit,
            "balance": grand_balance,
        }
        return grouped, totals

    def _build_header_html(self):
        self.ensure_one()
        company = self.env.company
        logo_uri = self._company_logo_uri()
        logo_html = f'<img src="{logo_uri}" class="company-logo"/>' if logo_uri else ""
        account_text = "All Accounts" if self.account_filter == "all" else ", ".join(
            ["%s - %s" % (a.code or "", a.name or "") for a in self.account_ids]
        )
        return f"""
            <div class="report-head">
                <div class="head-left">{logo_html}</div>
                <div class="head-center">
                    <div class="company-name">{self._safe(company.name)}</div>
                    <div class="report-name">Account Statement</div>
                    <div class="period">Period: {self._safe(self.date_from)} To {self._safe(self.date_to)}</div>
                    <div class="period">Accounts: {self._safe(account_text)}</div>
                </div>
                <div class="head-right">Printed By: {self._safe(self.env.user.name)}</div>
            </div>
        """

    def _build_table_html(self, groups, totals, pdf=False, show_journals=True):
        body = ""
        for group in groups:
            if not show_journals:
                body += f"""
                    <tr class="account-summary-row">
                        <td class="col-sn">{group['serial']}</td>
                        <td class="col-accid">{group['account_id']}</td>
                        <td class="col-accno">{self._safe(group['account_number'])}</td>
                        <td class="col-accname strong">{self._safe(group['account_name'])}</td>
                        <td class="num strong">{self._money(group['opening_balance'])}</td>
                        <td class="num strong">{self._money(group['debit'])}</td>
                        <td class="num strong">{self._money(group['credit'])}</td>
                        <td class="num strong">{self._money(group['balance'])}</td>
                    </tr>
                """
                continue

            journals_html = ""
            if group["journals"]:
                for journal in group["journals"]:
                    journals_html += f"""
                        <tr class="journal-line">
                            <td class="serial">{self._safe(str(group['serial']) + '.' + str(journal['serial']))}</td>
                            <td>{self._safe(journal['date'])}</td>
                            <td>{self._safe(journal['journal'])}</td>
                            <td>{self._safe(journal['entry'])}</td>
                            <td>{self._safe(journal['partner'])}</td>
                            <td>{self._safe(journal['label'])}</td>
                            <td class="num">{self._money(journal['debit'])}</td>
                            <td class="num">{self._money(journal['credit'])}</td>
                            <td class="num strong">{self._money(journal['balance'])}</td>
                        </tr>
                    """
            else:
                journals_html = """
                    <tr class="journal-line">
                        <td colspan="9" class="empty-row">No journal items found for this account.</td>
                    </tr>
                """

            journal_table = f"""
                <table class="journal-table">
                    <thead>
                        <tr>
                            <th class="serial">S.No</th>
                            <th>Date</th>
                            <th>Journal</th>
                            <th>Entry</th>
                            <th>Partner</th>
                            <th>Label</th>
                            <th class="num">Debit</th>
                            <th class="num">Credit</th>
                            <th class="num">Balance</th>
                        </tr>
                    </thead>
                    <tbody>{journals_html}</tbody>
                </table>
            """

            account_summary_grid = f"""
                <span class="summary-grid">
                    <span class="col-sn">{group['serial']}</span>
                    <span class="col-accid">{group['account_id']}</span>
                    <span class="col-accno">{self._safe(group['account_number'])}</span>
                    <span class="col-accname">{self._safe(group['account_name'])}</span>
                    <span class="col-num">{self._money(group['opening_balance'])}</span>
                    <span class="col-num">{self._money(group['debit'])}</span>
                    <span class="col-num">{self._money(group['credit'])}</span>
                    <span class="col-num strong">{self._money(group['balance'])}</span>
                </span>
            """

            if pdf:
                body += f"""
                    <tr class="account-row">
                        <td class="acc-main-cell" colspan="8">
                            <div class="account-summary pdf-summary">{account_summary_grid}</div>
                            {journal_table}
                        </td>
                    </tr>
                """
            else:
                body += f"""
                    <tr class="account-row">
                        <td class="acc-main-cell" colspan="8">
                            <details class="account-details">
                                <summary class="account-summary">{account_summary_grid}</summary>
                                {journal_table}
                            </details>
                        </td>
                    </tr>
                """

        if not body:
            body = """
                <tr><td colspan="8" class="empty-row big-empty">No records found for the selected account/date range.</td></tr>
            """

        return f"""
            <table class="account-main-table">
                <thead>
                    <tr>
                        <th class="col-sn">S.No</th>
                        <th class="col-accid">Account ID</th>
                        <th class="col-accno">Account Number</th>
                        <th class="col-accname">Account Name</th>
                        <th class="num">Opening</th>
                        <th class="num">Debit</th>
                        <th class="num">Credit</th>
                        <th class="num">Closing</th>
                    </tr>
                </thead>
                <tbody>{body}</tbody>
                <tfoot>
                    <tr>
                        <td colspan="4" class="strong">Grand Total</td>
                        <td class="num strong">{self._money(totals['opening_balance'])}</td>
                        <td class="num strong">{self._money(totals['debit'])}</td>
                        <td class="num strong">{self._money(totals['credit'])}</td>
                        <td class="num strong">{self._money(totals['balance'])}</td>
                    </tr>
                </tfoot>
            </table>
        """

    def _build_html(self, pdf=False, include_journals=True, line_limit_per_account=None):
        self.ensure_one()
        groups, totals = self._prepare_data(include_journals=include_journals, line_limit_per_account=line_limit_per_account)
        return f"""
            <div class="as-page">
                <style>
                    .as-page {{
                        background: #fff;
                        padding: {'4px' if pdf else '24px'};
                        color: #111827;
                        font-family: Arial, sans-serif;
                        font-size: {'12px' if pdf else '12px'};
                        width: 100%;
                        box-sizing: border-box;
                        text-align: left;
                    }}
                    .as-card {{
                        max-width: {'none' if pdf else '1360px'};
                        width: {'100%' if pdf else '92%'};
                        margin: 0 auto;
                        border: 1px solid #d9dde3;
                        border-radius: 4px;
                        padding: {'12px 14px' if pdf else '22px 26px'};
                        background: white;
                        box-sizing: border-box;
                    }}
                    .report-head {{ display: table; width: 100%; margin-bottom: 22px; min-height: 76px; }}
                    .head-left, .head-center, .head-right {{ display: table-cell; vertical-align: top; }}
                    .head-left {{ width: 18%; text-align: left; }}
                    .head-center {{ width: 62%; text-align: center; padding-top: 4px; }}
                    .head-right {{ width: 20%; text-align: right; font-size: 11px; color: #374151; padding-top: 5px; white-space: nowrap; }}
                    .company-logo {{ max-width: 120px; max-height: 64px; width: auto; height: auto; object-fit: contain; }}
                    .company-name {{ font-size: 15px; font-weight: 700; margin-bottom: 12px; }}
                    .report-name {{ font-size: 17px; font-weight: 700; margin-bottom: 4px; }}
                    .period {{ font-size: 12px; color: #374151; margin-top: 2px; }}
                    .account-main-table {{ width: 100%; border-collapse: collapse; font-size: {'12px' if pdf else '12px'}; margin-top: 10px; table-layout: auto !important; }}
                    .account-main-table th {{ background: #f1f3f6; border-bottom: 1px solid #cfd4dc; padding: {'7px 6px' if pdf else '9px 8px'}; text-align: left; font-weight: 700; white-space: nowrap; }}
                    .account-main-table td {{ border-bottom: 1px solid #dce1e8; padding: 0; vertical-align: top; }}
                    .account-main-table tfoot td {{ background: #f3f4f6; border: 1px solid #cfd4dc; padding: 10px 8px; }}
                    .acc-main-cell {{ padding: 0 !important; }}
                    .account-details {{ display: block; }}
                    .account-summary {{ display: block; background: #eef2f7; padding: 0; cursor: pointer; font-weight: 700; border-left: 1px solid #d1d5db; border-right: 1px solid #d1d5db; }}
                    .pdf-summary {{ cursor: default; }}
                    .summary-grid {{ display: grid; grid-template-columns: {'45px 75px 105px 1fr 105px 105px 105px 105px' if pdf else '60px 100px 145px minmax(320px, 1fr) 130px 130px 130px 130px'}; align-items: center; column-gap: 0; width: 100%; }}
                    .summary-grid span {{ padding: {'6px 6px' if pdf else '9px 8px'}; box-sizing: border-box; }}
                    .col-sn {{ width: {'45px' if pdf else '55px'}; text-align: center; }}
                    .col-accid {{ width: {'75px' if pdf else '95px'}; }}
                    .col-accno {{ width: {'105px' if pdf else '135px'}; }}
                    .col-accname {{ min-width: 220px; }}
                    .col-num {{ text-align: right; white-space: nowrap; }}
                    .journal-table {{ width: 100%; border-collapse: collapse; font-size: {'10px' if pdf else '11px'}; margin: 0; table-layout: auto !important; }}
                    .journal-table th {{ background: #f9fafb; border-top: 1px solid #cfd4dc; border-bottom: 1px solid #cfd4dc; padding: 7px 8px; text-align: left; font-weight: 700; }}
                    .journal-table td {{ border-bottom: 1px solid #e5e7eb; padding: 7px 8px; vertical-align: top; }}
                    .serial {{ width: 55px; text-align: center; }}
                    .num {{ text-align: right !important; white-space: nowrap; }}
                    .strong {{ font-weight: 700; }}
                    .empty-row {{ text-align: center; color: #6b7280; padding: 15px !important; }}
                    .big-empty {{ border: 1px solid #e5e7eb; background: #f9fafb; }}
                    .grand-total-table {{ width: 100%; border-collapse: collapse; margin-top: 14px; font-size: 12px; }}
                    .grand-total-table td {{ background: #f3f4f6; font-weight: 800; border: 1px solid #cfd4dc; padding: 9px 10px; }}
                    table {{ page-break-inside: auto; }}
                    tr {{ page-break-inside: avoid; page-break-after: auto; }}
                    thead {{ display: table-header-group; }}
                    tfoot {{ display: table-footer-group; }}
                </style>
                <div class="as-card">
                    {self._build_header_html()}
                    {self._build_table_html(groups, totals, pdf=pdf, show_journals=include_journals)}
                </div>
            </div>
        """


    def _build_pdf_folded_html(self):
        """Build a stable folded/summary PDF.

        The preview and Excel can contain journal details, but PDF should remain
        folded/summary to avoid wkhtmltopdf FD_SETSIZE and memory errors on
        large account statement reports.
        """
        self.ensure_one()
        return self._build_html(pdf=True, include_journals=False)


    def _build_pdf_excel_like_html(self):
        # Build PDF output in the same unfolded/detail style as Excel.
        self.ensure_one()
        groups, totals = self._prepare_data(include_journals=True)

        def fmt_date(value):
            return value.strftime('%Y-%m-%d') if hasattr(value, 'strftime') else self._safe(value)

        rows = []
        for group in groups:
            rows.append({
                'type': 'account',
                'cells': [group['serial'], group['account_id'], group['account_number'], group['account_name'], self._money(group['opening_balance']), self._money(group['debit']), self._money(group['credit']), self._money(group['balance'])],
            })
            rows.append({'type': 'journal_header', 'cells': ['S.No', 'Date', 'Journal', 'Entry', 'Partner', 'Label', 'Debit', 'Credit', 'Balance']})
            if group.get('journals'):
                for journal in group['journals']:
                    rows.append({
                        'type': 'journal',
                        'cells': ['%s.%s' % (group['serial'], journal['serial']), fmt_date(journal['date']), journal['journal'], journal['entry'], journal['partner'], journal['label'], self._money(journal['debit']), self._money(journal['credit']), self._money(journal['balance'])],
                    })
            else:
                rows.append({'type': 'empty', 'cells': ['No journal items found for this account.']})
            rows.append({'type': 'total', 'cells': ['Total %s - %s' % (group['account_number'], group['account_name']), '', '', '', self._money(group['opening_balance']), self._money(group['debit']), self._money(group['credit']), self._money(group['balance'])]})
            rows.append({'type': 'spacer', 'cells': ['']})

        if not rows:
            rows.append({'type': 'empty', 'cells': ['No records found for the selected account/date range.']})

        rows_per_page = 32
        chunks = [rows[i:i + rows_per_page] for i in range(0, len(rows), rows_per_page)]

        def render_cells(row):
            typ = row['type']
            cells = row['cells']
            if typ == 'account':
                return '<tr class="account-row">' + ''.join([
                    '<td class="center w-sn">%s</td>' % self._safe(cells[0]),
                    '<td class="center w-accid">%s</td>' % self._safe(cells[1]),
                    '<td class="w-accno">%s</td>' % self._safe(cells[2]),
                    '<td class="strong w-name">%s</td>' % self._safe(cells[3]),
                    '<td class="num">%s</td>' % self._safe(cells[4]),
                    '<td class="num">%s</td>' % self._safe(cells[5]),
                    '<td class="num">%s</td>' % self._safe(cells[6]),
                    '<td class="num">%s</td>' % self._safe(cells[7]),
                    '<td></td>',
                ]) + '</tr>'
            if typ == 'journal_header':
                return '<tr class="journal-header">' + ''.join('<td>%s</td>' % self._safe(c) for c in cells) + '</tr>'
            if typ == 'journal':
                return '<tr class="journal-row">' + ''.join([
                    '<td class="center">%s</td>' % self._safe(cells[0]),
                    '<td class="center">%s</td>' % self._safe(cells[1]),
                    '<td>%s</td>' % self._safe(cells[2]),
                    '<td>%s</td>' % self._safe(cells[3]),
                    '<td>%s</td>' % self._safe(cells[4]),
                    '<td>%s</td>' % self._safe(cells[5]),
                    '<td class="num">%s</td>' % self._safe(cells[6]),
                    '<td class="num">%s</td>' % self._safe(cells[7]),
                    '<td class="num">%s</td>' % self._safe(cells[8]),
                ]) + '</tr>'
            if typ == 'total':
                return '<tr class="total-row"><td colspan="4">%s</td><td class="num">%s</td><td class="num">%s</td><td class="num">%s</td><td class="num">%s</td><td></td></tr>' % (self._safe(cells[0]), self._safe(cells[4]), self._safe(cells[5]), self._safe(cells[6]), self._safe(cells[7]))
            if typ == 'spacer':
                return '<tr class="spacer-row"><td colspan="9"></td></tr>'
            return '<tr><td colspan="9" class="empty-row">%s</td></tr>' % self._safe(cells[0])

        pages_html = ''
        for idx, chunk in enumerate(chunks, start=1):
            body = ''.join(render_cells(r) for r in chunk)
            page_break = ' page-break-after: always;' if idx != len(chunks) else ''
            pages_html += """
                <div class="pdf-page" style="%s">
                    %s
                    <table class="pdf-excel-table">
                        <thead>
                            <tr>
                                <th class="w-sn">S.No</th>
                                <th class="w-accid">Account ID</th>
                                <th class="w-accno">Account Number</th>
                                <th class="w-name">Account Name</th>
                                <th>Opening</th>
                                <th>Debit</th>
                                <th>Credit</th>
                                <th>Closing</th>
                                <th></th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            """ % (page_break, self._build_header_html(), body)

        return """
            <div class="as-pdf-excel">
                <style>
                    .as-pdf-excel { font-family: Arial, sans-serif; font-size: 10px; color: #000; }
                    .pdf-page { width: 100%%; box-sizing: border-box; }
                    .report-head { display: table; width: 100%%; margin-bottom: 12px; min-height: 58px; }
                    .head-left, .head-center, .head-right { display: table-cell; vertical-align: top; }
                    .head-left { width: 24%%; text-align: left; }
                    .head-center { width: 52%%; text-align: center; padding-top: 2px; }
                    .head-right { width: 24%%; text-align: right; font-size: 9px; padding-top: 4px; white-space: nowrap; }
                    .company-logo { max-width: 105px; max-height: 50px; width: auto; height: auto; object-fit: contain; }
                    .company-name { font-size: 12px; font-weight: 700; margin-bottom: 5px; }
                    .report-name { font-size: 14px; font-weight: 700; margin-bottom: 3px; }
                    .period { font-size: 9px; margin-top: 1px; }
                    .pdf-excel-table { width: 100%%; border-collapse: collapse; table-layout: fixed; }
                    .pdf-excel-table th, .pdf-excel-table td { border: 1px solid #333; padding: 3px 4px; vertical-align: top; line-height: 1.15; overflow: hidden; }
                    .pdf-excel-table th { background: #f1f3f6; text-align: center; font-weight: 700; }
                    .account-row td { background: #eef2f7; font-weight: 700; }
                    .journal-header td { background: #f9fafb; font-weight: 700; text-align: center; }
                    .journal-row td { font-weight: 400; }
                    .total-row td { background: #f3f4f6; font-weight: 700; }
                    .spacer-row td { border-left: 0; border-right: 0; height: 7px; padding: 0; }
                    .empty-row { text-align: center; padding: 10px !important; }
                    .center { text-align: center; }
                    .num { text-align: right; white-space: nowrap; }
                    .strong { font-weight: 700; }
                    .w-sn { width: 5%%; }
                    .w-accid { width: 7%%; }
                    .w-accno { width: 10%%; }
                    .w-name { width: 28%%; }
                    table { page-break-inside: auto; }
                    tr { page-break-inside: avoid; page-break-after: auto; }
                    thead { display: table-header-group; }
                </style>
                %s
            </div>
        """ % pages_html

    def action_load_preview(self):
        for rec in self:
            if rec.account_filter == "selected" and not rec.account_ids:
                rec.preview_html = "<p style='color:red;'>Please select at least one account.</p>"
            else:
                # Keep preview folded by default, but load journal rows also.
                # Limit each account in preview to avoid browser/server MemoryError for large yearly data.
                rec.preview_html = rec._build_html(include_journals=True, line_limit_per_account=None)
        return True

    def action_print_pdf(self):
        self.ensure_one()
        # PDF should not store/render every journal item inside preview_html.
        # Large detailed HTML can make wkhtmltopdf fail with FD_SETSIZE / buffer errors.
        # The PDF template calls _build_html(pdf=True, include_journals=False) directly.
        return self.env.ref("financial_reports.action_account_statement_pdf").report_action(self)

    def action_export_excel(self):
        self.ensure_one()
        groups, totals = self._prepare_data()

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet("Account Statement")

        title_fmt = workbook.add_format({
            "bold": True,
            "font_size": 16,
            "align": "center",
            "valign": "vcenter",
        })
        company_fmt = workbook.add_format({
            "bold": True,
            "font_size": 12,
            "align": "center",
            "valign": "vcenter",
        })
        info_fmt = workbook.add_format({
            "font_size": 10,
            "align": "center",
            "valign": "vcenter",
        })
        printed_fmt = workbook.add_format({
            "font_size": 9,
            "align": "right",
            "valign": "vcenter",
        })
        header_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#F1F3F6",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        })
        account_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#EEF2F7",
            "border": 1,
            "align": "left",
            "valign": "vcenter",
        })
        account_center_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#EEF2F7",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        })
        account_num_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#EEF2F7",
            "border": 1,
            "num_format": "#,##0.00",
            "align": "right",
            "valign": "vcenter",
        })
        journal_header_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#F9FAFB",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        })
        text_fmt = workbook.add_format({
            "border": 1,
            "valign": "top",
        })
        center_fmt = workbook.add_format({
            "border": 1,
            "align": "center",
            "valign": "top",
        })
        num_fmt = workbook.add_format({
            "border": 1,
            "num_format": "#,##0.00",
            "align": "right",
            "valign": "top",
        })
        total_label_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#F3F4F6",
            "border": 1,
            "align": "left",
            "valign": "vcenter",
        })
        total_num_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#F3F4F6",
            "border": 1,
            "num_format": "#,##0.00",
            "align": "right",
            "valign": "vcenter",
        })
        empty_fmt = workbook.add_format({
            "italic": True,
            "font_color": "#6B7280",
            "border": 1,
            "align": "center",
        })

        sheet.hide_gridlines(2)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(left=0.25, right=0.25, top=0.5, bottom=0.5)

        # Column widths like PDF/table preview
        sheet.set_column(0, 0, 8)    # S.No
        sheet.set_column(1, 1, 12)   # Account ID / Date
        sheet.set_column(2, 2, 16)   # Account Number / Journal
        sheet.set_column(3, 3, 24)   # Account Name / Entry
        sheet.set_column(4, 4, 15)   # Opening / Partner
        sheet.set_column(5, 5, 22)   # Debit / Label
        sheet.set_column(6, 6, 15)   # Credit / Debit
        sheet.set_column(7, 7, 15)   # Closing / Credit
        sheet.set_column(8, 8, 15)   # Balance

        account_text = "All Accounts" if self.account_filter == "all" else ", ".join([
            "%s - %s" % (a.code or "", a.name or "") for a in self.account_ids
        ])

        # Header area similar to PDF
        sheet.merge_range(0, 0, 3, 2, "", info_fmt)
        if self.env.company.logo:
            try:
                logo_stream = io.BytesIO(base64.b64decode(self.env.company.logo))
                sheet.insert_image(0, 0, "company_logo.png", {
                    "image_data": logo_stream,
                    "x_offset": 8,
                    "y_offset": 6,
                    "x_scale": 0.45,
                    "y_scale": 0.45,
                })
            except Exception:
                sheet.write(0, 0, "Logo", info_fmt)
        else:
            sheet.write(0, 0, "Logo", info_fmt)

        sheet.merge_range(0, 3, 0, 5, self.env.company.name or "", company_fmt)
        sheet.merge_range(0, 6, 0, 8, "Printed By: %s" % (self.env.user.name or ""), printed_fmt)
        sheet.merge_range(1, 3, 1, 5, "Account Statement", title_fmt)
        sheet.merge_range(2, 3, 2, 5, "Period: %s To %s" % (self.date_from or "", self.date_to or ""), info_fmt)
        sheet.merge_range(3, 3, 3, 5, "Accounts: %s" % account_text, info_fmt)

        row_idx = 5
        main_headers = ["S.No", "Account ID", "Account Number", "Account Name", "Opening", "Debit", "Credit", "Closing", ""]
        for col, header in enumerate(main_headers):
            if header:
                sheet.write(row_idx, col, header, header_fmt)
            else:
                sheet.write(row_idx, col, "", header_fmt)
        row_idx += 1

        if not groups:
            sheet.merge_range(row_idx, 0, row_idx, 8, "No records found for the selected account/date range.", empty_fmt)
            row_idx += 1

        for group in groups:
            # Main account summary row exactly like PDF preview main table
            sheet.write(row_idx, 0, group["serial"], account_center_fmt)
            sheet.write(row_idx, 1, group["account_id"], account_center_fmt)
            sheet.write(row_idx, 2, group["account_number"], account_fmt)
            sheet.write(row_idx, 3, group["account_name"], account_fmt)
            sheet.write_number(row_idx, 4, group["opening_balance"], account_num_fmt)
            sheet.write_number(row_idx, 5, group["debit"], account_num_fmt)
            sheet.write_number(row_idx, 6, group["credit"], account_num_fmt)
            sheet.write_number(row_idx, 7, group["balance"], account_num_fmt)
            sheet.write(row_idx, 8, "", account_fmt)
            row_idx += 1

            # Journal detail table under the account, same as PDF expanded detail
            journal_headers = ["S.No", "Date", "Journal", "Entry", "Partner", "Label", "Debit", "Credit", "Balance"]
            for col, header in enumerate(journal_headers):
                sheet.write(row_idx, col, header, journal_header_fmt)
            row_idx += 1

            if group["journals"]:
                for journal in group["journals"]:
                    sheet.write(row_idx, 0, "%s.%s" % (group["serial"], journal["serial"]), center_fmt)
                    sheet.write(row_idx, 1, str(journal["date"] or ""), center_fmt)
                    sheet.write(row_idx, 2, journal["journal"], text_fmt)
                    sheet.write(row_idx, 3, journal["entry"], text_fmt)
                    sheet.write(row_idx, 4, journal["partner"], text_fmt)
                    sheet.write(row_idx, 5, journal["label"], text_fmt)
                    sheet.write_number(row_idx, 6, journal["debit"], num_fmt)
                    sheet.write_number(row_idx, 7, journal["credit"], num_fmt)
                    sheet.write_number(row_idx, 8, journal["balance"], num_fmt)
                    row_idx += 1
            else:
                sheet.merge_range(row_idx, 0, row_idx, 8, "No journal items found for this account.", empty_fmt)
                row_idx += 1

            # Total row per account
            sheet.merge_range(row_idx, 0, row_idx, 3, "Total %s - %s" % (group["account_number"], group["account_name"]), total_label_fmt)
            sheet.write_number(row_idx, 4, group["opening_balance"], total_num_fmt)
            sheet.write_number(row_idx, 5, group["debit"], total_num_fmt)
            sheet.write_number(row_idx, 6, group["credit"], total_num_fmt)
            sheet.write_number(row_idx, 7, group["balance"], total_num_fmt)
            sheet.write(row_idx, 8, "", total_num_fmt)
            row_idx += 2

        # Grand total row
        sheet.merge_range(row_idx, 0, row_idx, 3, "Grand Total", total_label_fmt)
        sheet.write_number(row_idx, 4, totals["opening_balance"], total_num_fmt)
        sheet.write_number(row_idx, 5, totals["debit"], total_num_fmt)
        sheet.write_number(row_idx, 6, totals["credit"], total_num_fmt)
        sheet.write_number(row_idx, 7, totals["balance"], total_num_fmt)
        sheet.write(row_idx, 8, "", total_num_fmt)

        sheet.freeze_panes(6, 0)
        workbook.close()
        output.seek(0)

        self.excel_file = base64.b64encode(output.read())
        self.excel_filename = "Account Statement.xlsx"

        return {
            "type": "ir.actions.act_url",
            "url": (
                "/web/content/?model=%s&id=%s&field=excel_file"
                "&filename_field=excel_filename&download=true"
            ) % (self._name, self.id),
            "target": "self",
        }
