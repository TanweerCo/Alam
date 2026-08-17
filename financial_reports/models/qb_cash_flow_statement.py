# -*- coding: utf-8 -*-
import base64
import io
from datetime import timedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class QBCashFlowStatement(models.Model):
    _name = "qb.cash.flow.statement"
    _description = "QuickBooks Style Cash Flow Statement"

    name = fields.Char(default="Cash Flow Statement", required=True)
    date_from = fields.Date(string="From Date", required=True)
    date_to = fields.Date(string="To Date", required=True)
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    target_move = fields.Selection(
        [("posted", "Posted Entries"), ("all", "All Entries")],
        string="Target Moves",
        default="posted",
        required=True,
    )
    show_previous_year = fields.Boolean(string="Show Previous Year")
    report_html = fields.Html(string="Report", sanitize=False, readonly=True)
    excel_file = fields.Binary(readonly=True)
    excel_filename = fields.Char(readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        today = fields.Date.context_today(self)
        vals.setdefault("date_from", today.replace(month=1, day=1))
        vals.setdefault("date_to", today)
        return vals

    def _validate_dates(self):
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_from > rec.date_to:
                raise UserError(_("From Date cannot be greater than To Date."))

    def _state_domain(self):
        self.ensure_one()
        if self.target_move == "posted":
            return [("move_id.state", "=", "posted")]
        return [("move_id.state", "!=", "cancel")]

    def _sum_balance(self, domain):
        result = self.env["account.move.line"].read_group(
            domain,
            ["balance:sum"],
            [],
            lazy=False,
        )
        return result[0].get("balance", 0.0) if result else 0.0

    def _get_previous_period(self):
        self.ensure_one()
        try:
            prev_from = self.date_from.replace(year=self.date_from.year - 1)
            prev_to = self.date_to.replace(year=self.date_to.year - 1)
        except ValueError:
            prev_from = self.date_from - timedelta(days=365)
            prev_to = self.date_to - timedelta(days=365)
        return prev_from, prev_to

    def _get_net_income_for_period(self, date_from, date_to):
        self.ensure_one()
        domain = [
            ("date", ">=", date_from),
            ("date", "<=", date_to),
            ("company_id", "=", self.company_id.id),
            ("account_id.account_type", "in", [
                "income", "income_other",
                "expense", "expense_depreciation", "expense_direct_cost",
            ]),
        ]
        domain += self._state_domain()
        return -self._sum_balance(domain)

    def _get_cash_balance_for_date(self, date_to):
        self.ensure_one()
        domain = [
            ("date", "<=", date_to),
            ("company_id", "=", self.company_id.id),
            ("account_id.account_type", "in", ["asset_cash", "liability_credit_card"]),
        ]
        domain += self._state_domain()
        return self._sum_balance(domain)

    def _get_accounts_by_types(self, types):
        self.ensure_one()
        return self.env["account.account"].search([
            ("company_id", "=", self.company_id.id),
            ("account_type", "in", types),
            ("deprecated", "=", False),
        ], order="code, name")

    def _is_excluded_financing_account(self, account):
        """Exclude profit/retained earning accounts from Financing Activities.

        Net Income is already shown at the top of the cash flow statement.
        Retained Earnings / Current Year Earnings should not be shown again
        in Financing Activities, otherwise profit will be counted twice.
        """
        name = (account.name or "").lower()
        code = account.code or ""

        excluded_keywords = [
            "retained earnings",
            "retained profit",
            "current year earnings",
            "current year profit",
            "current year retained",
            "accumulated profit",
            "profit and loss",
            "undistributed profits",
        ]

        if code == "312020001":
            return True

        if account.account_type == "equity_unaffected":
            return True

        return any(keyword in name for keyword in excluded_keywords)

    def _get_change_lines_by_types_for_period(self, types, date_from, date_to, exclude_financing_profit_accounts=False):
        self.ensure_one()
        before_date = date_from - timedelta(days=1)

        accounts = self._get_accounts_by_types(types)
        if exclude_financing_profit_accounts:
            accounts = accounts.filtered(lambda account: not self._is_excluded_financing_account(account))
        if not accounts:
            return []

        account_map = {account.id: account for account in accounts}

        base_domain = [
            ("company_id", "=", self.company_id.id),
            ("account_id", "in", accounts.ids),
        ] + self._state_domain()

        opening_groups = self.env["account.move.line"].read_group(
            base_domain + [("date", "<=", before_date)],
            ["balance:sum"],
            ["account_id"],
            lazy=False,
        )
        closing_groups = self.env["account.move.line"].read_group(
            base_domain + [("date", "<=", date_to)],
            ["balance:sum"],
            ["account_id"],
            lazy=False,
        )

        opening_map = {
            group["account_id"][0]: group.get("balance", 0.0)
            for group in opening_groups
            if group.get("account_id")
        }
        closing_map = {
            group["account_id"][0]: group.get("balance", 0.0)
            for group in closing_groups
            if group.get("account_id")
        }

        lines = []
        all_account_ids = set(opening_map) | set(closing_map)
        for account_id in sorted(all_account_ids, key=lambda aid: ((account_map[aid].code or ""), account_map[aid].name or "")):
            account = account_map[account_id]
            difference = closing_map.get(account_id, 0.0) - opening_map.get(account_id, 0.0)
            amount = -difference
            if round(amount, 2) != 0.0:
                lines.append({
                    "account_id": account_id,
                    "code": account.code or "",
                    "name": account.name or "",
                    "amount": amount,
                })
        return lines

    def _get_single_period_data(self, date_from, date_to):
        self.ensure_one()

        net_income = self._get_net_income_for_period(date_from, date_to)

        operating_types = [
            "asset_receivable",
            "asset_current",
            "asset_prepayments",
            "liability_payable",
            "liability_current",
        ]
        investing_types = [
            "asset_fixed",
            "asset_non_current",
            "liability_non_current",
        ]
        financing_types = [
            "equity",
            "equity_unaffected",
        ]

        operating_lines = self._get_change_lines_by_types_for_period(operating_types, date_from, date_to)
        investing_lines = self._get_change_lines_by_types_for_period(investing_types, date_from, date_to)
        financing_lines = self._get_change_lines_by_types_for_period(
            financing_types,
            date_from,
            date_to,
            exclude_financing_profit_accounts=True,
        )

        operating_adjustments = sum(line["amount"] for line in operating_lines)
        net_operating = net_income + operating_adjustments
        net_investing = sum(line["amount"] for line in investing_lines)
        net_financing = sum(line["amount"] for line in financing_lines)

        cash_beginning = self._get_cash_balance_for_date(date_from - timedelta(days=1))
        cash_end = self._get_cash_balance_for_date(date_to)
        net_cash_increase = cash_end - cash_beginning

        return {
            "date_from": date_from,
            "date_to": date_to,
            "net_income": net_income,
            "operating_lines": operating_lines,
            "net_operating": net_operating,
            "investing_lines": investing_lines,
            "net_investing": net_investing,
            "financing_lines": financing_lines,
            "net_financing": net_financing,
            "net_cash_increase": net_cash_increase,
            "cash_beginning": cash_beginning,
            "cash_end": cash_end,
        }

    def _merge_lines(self, current_lines, previous_lines):
        line_map = {}
        for line in current_lines:
            key = line.get("account_id")
            line_map[key] = {
                "code": line["code"],
                "name": line["name"],
                "amount": line["amount"],
                "previous_amount": 0.0,
            }
        for line in previous_lines:
            key = line.get("account_id")
            if key not in line_map:
                line_map[key] = {
                    "code": line["code"],
                    "name": line["name"],
                    "amount": 0.0,
                    "previous_amount": line["amount"],
                }
            else:
                line_map[key]["previous_amount"] = line["amount"]
        return sorted(line_map.values(), key=lambda x: (x["code"], x["name"]))

    def _get_report_data(self):
        self.ensure_one()
        self._validate_dates()

        current = self._get_single_period_data(self.date_from, self.date_to)
        previous = False

        if self.show_previous_year:
            prev_from, prev_to = self._get_previous_period()
            previous = self._get_single_period_data(prev_from, prev_to)

            current["operating_lines"] = self._merge_lines(current["operating_lines"], previous["operating_lines"])
            current["investing_lines"] = self._merge_lines(current["investing_lines"], previous["investing_lines"])
            current["financing_lines"] = self._merge_lines(current["financing_lines"], previous["financing_lines"])

        return {
            "company": self.company_id,
            "user": self.env.user,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "target_move": dict(self._fields["target_move"].selection).get(self.target_move),
            "currency": self.company_id.currency_id,
            "show_previous_year": self.show_previous_year,
            "current": current,
            "previous": previous,
            "net_income": current["net_income"],
            "operating_lines": current["operating_lines"],
            "net_operating": current["net_operating"],
            "investing_lines": current["investing_lines"],
            "net_investing": current["net_investing"],
            "financing_lines": current["financing_lines"],
            "net_financing": current["net_financing"],
            "net_cash_increase": current["net_cash_increase"],
            "cash_beginning": current["cash_beginning"],
            "cash_end": current["cash_end"],
        }

    def _fmt_amount(self, amount):
        return "{:,.2f}".format(amount or 0.0)

    def _build_html(self, data):
        show_prev = data["show_previous_year"]
        previous = data["previous"]

        def amount_cells(current_amount, prev_amount=0.0, bold=False):
            cls = "fw-bold" if bold else ""
            html = '<td class="text-end %s">%s</td>' % (cls, self._fmt_amount(current_amount))
            if show_prev:
                html += '<td class="text-end %s">%s</td>' % (cls, self._fmt_amount(prev_amount))
            return html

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

        def section_row(title, row_class, arrow_id):
            return """
                <tr style="background:#d9d9d9; cursor:pointer;" onclick="%s">
                    <td colspan="%s">
                        <strong><span id="%s">▼</span> %s</strong>
                    </td>
                </tr>
            """ % (toggle_onclick(row_class, arrow_id), 4 if show_prev else 3, arrow_id, title)

        def line_row(sl_no, code, name, amount, prev_amount=0.0, row_class=""):
            label = ("%s %s" % (code, name)).strip()
            return """
                <tr class="%s">
                    <td class="text-center">%s</td>
                    <td class="ps-5">%s</td>
                    %s
                </tr>
            """ % (row_class, sl_no, label, amount_cells(amount, prev_amount))

        prev_header = ""
        if show_prev:
            prev_header = "<th class='text-end'>%s - %s</th>" % (previous["date_from"], previous["date_to"])

        colspan = 4 if show_prev else 3

        html = """
        <div class="o_qbcf_report p-3">
            <div class="mb-3" style="max-width:900px;margin:auto;">
                <div class="row align-items-center">
                    <div class="col-3">
                        <img src="/web/image/res.company/%s/logo" style="max-height:70px;max-width:160px;"/>
                    </div>
                    <div class="col-6 text-center">
                        <h3 class="mb-1">%s</h3>
                        <h4 class="mb-1">Statement of Cash Flows</h4>
                        <h5>%s through %s</h5>
                    </div>
                    <div class="col-3 text-end">
                        <div><strong>User:</strong> %s</div>
                    </div>
                </div>
            </div>
            <table class="table table-sm" style="max-width:900px;margin:auto;">
                <thead>
                    <tr>
                        <th style="width:70px;">Sl No</th>
                        <th></th>
                        <th class="text-end">%s - %s</th>
                        %s
                    </tr>
                </thead>
                <tbody>
        """ % (
            data["company"].id,
            data["company"].name,
            data["date_from"],
            data["date_to"],
            data["user"].name,
            data["date_from"],
            data["date_to"],
            prev_header,
        )

        html += section_row("OPERATING ACTIVITIES", "qbcf_operating_row", "qbcf_operating_arrow")
        html += """
            <tr class="qbcf_operating_row">
                <td></td>
                <td class="ps-4 fw-bold">Net Income</td>
                %s
            </tr>
            <tr class="qbcf_operating_row" style="background:#f4f4f4; cursor:pointer;" onclick="%s">
                <td colspan="%s" class="ps-4 fw-bold">
                    <span id="qbcf_adjustment_arrow">▼</span> Adjustments to reconcile Net Income
                </td>
            </tr>
            <tr class="qbcf_operating_row qbcf_adjustment_row" style="background:#f8f8f8; cursor:pointer;" onclick="%s">
                <td colspan="%s" class="ps-5 fw-bold">
                    <span id="qbcf_operation_detail_arrow">▼</span> to net cash provided by operations:
                </td>
            </tr>
        """ % (
            amount_cells(data["current"]["net_income"], previous["net_income"] if show_prev else 0.0),
            toggle_onclick("qbcf_adjustment_row", "qbcf_adjustment_arrow"),
            colspan,
            toggle_onclick("qbcf_operation_detail_row", "qbcf_operation_detail_arrow"),
            colspan,
        )

        if data["operating_lines"]:
            for serial, line in enumerate(data["operating_lines"], start=1):
                html += line_row(serial, line["code"], line["name"], line.get("amount", 0.0), line.get("previous_amount", 0.0), "qbcf_operating_row qbcf_adjustment_row qbcf_operation_detail_row")
        else:
            html += '<tr class="qbcf_operating_row qbcf_adjustment_row qbcf_operation_detail_row"><td></td><td class="ps-5">No records</td>%s</tr>' % amount_cells(0.0, 0.0)

        html += """
            <tr class="qbcf_operating_row" style="background:#eaf2f8;">
                <td></td>
                <td class="ps-4 fw-bold">Net cash provided by Operating Activities</td>
                %s
            </tr>
        """ % amount_cells(data["current"]["net_operating"], previous["net_operating"] if show_prev else 0.0, True)

        html += section_row("INVESTING ACTIVITIES", "qbcf_investing_row", "qbcf_investing_arrow")
        if data["investing_lines"]:
            for serial, line in enumerate(data["investing_lines"], start=1):
                html += line_row(serial, line["code"], line["name"], line.get("amount", 0.0), line.get("previous_amount", 0.0), "qbcf_investing_row")
        else:
            html += '<tr class="qbcf_investing_row"><td></td><td class="ps-5">No records</td>%s</tr>' % amount_cells(0.0, 0.0)

        html += """
            <tr class="qbcf_investing_row" style="background:#eaf2f8;">
                <td></td>
                <td class="ps-4 fw-bold">Net cash provided by Investing Activities</td>
                %s
            </tr>
        """ % amount_cells(data["current"]["net_investing"], previous["net_investing"] if show_prev else 0.0, True)

        html += section_row("FINANCING ACTIVITIES", "qbcf_financing_row", "qbcf_financing_arrow")
        if data["financing_lines"]:
            for serial, line in enumerate(data["financing_lines"], start=1):
                html += line_row(serial, line["code"], line["name"], line.get("amount", 0.0), line.get("previous_amount", 0.0), "qbcf_financing_row")
        else:
            html += '<tr class="qbcf_financing_row"><td></td><td class="ps-5">No records</td>%s</tr>' % amount_cells(0.0, 0.0)

        html += """
            <tr class="qbcf_financing_row" style="background:#eaf2f8;">
                <td></td>
                <td class="ps-4 fw-bold">Net cash provided by Financing Activities</td>
                %s
            </tr>
            <tr style="background:#eaf2f8;">
                <td></td>
                <td class="ps-4 fw-bold">Net cash increase for period</td>
                %s
            </tr>
            <tr>
                <td></td>
                <td class="ps-4 fw-bold">Cash at beginning of period</td>
                %s
            </tr>
            <tr style="background:#eaf2f8;">
                <td></td>
                <td class="ps-4 fw-bold">Cash at end of period</td>
                %s
            </tr>
                </tbody>
            </table>
        </div>
        """ % (
            amount_cells(data["current"]["net_financing"], previous["net_financing"] if show_prev else 0.0, True),
            amount_cells(data["current"]["net_cash_increase"], previous["net_cash_increase"] if show_prev else 0.0, True),
            amount_cells(data["current"]["cash_beginning"], previous["cash_beginning"] if show_prev else 0.0, True),
            amount_cells(data["current"]["cash_end"], previous["cash_end"] if show_prev else 0.0, True),
        )
        return Markup(html)

    def action_search(self):
        self.ensure_one()
        data = self._get_report_data()
        self.report_html = self._build_html(data)
        return True

    def action_reset(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        self.write({
            "date_from": today.replace(month=1, day=1),
            "date_to": today,
            "target_move": "posted",
            "show_previous_year": False,
            "report_html": False,
        })
        return True

    def action_print_pdf(self):
        self.ensure_one()
        self.action_search()
        return self.env.ref("financial_reports.action_report_qb_cash_flow").report_action(self)

    def action_export_xlsx(self):
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError:
            raise UserError(_("Python package xlsxwriter is required to export Excel."))

        data = self._get_report_data()
        show_prev = data["show_previous_year"]
        previous = data["previous"]

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet(_("Cash Flow"))

        # Page setup
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(0.25, 0.25, 0.35, 0.35)

        # Formats
        title_fmt = workbook.add_format({
            "bold": True,
            "font_size": 14,
            "align": "center",
            "valign": "vcenter",
        })
        subtitle_fmt = workbook.add_format({
            "bold": True,
            "font_size": 11,
            "align": "center",
            "valign": "vcenter",
        })
        info_fmt = workbook.add_format({
            "bold": True,
            "font_size": 10,
            "align": "right",
            "valign": "vcenter",
        })
        period_header_fmt = workbook.add_format({
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#FFFFFF",
        })
        section_fmt = workbook.add_format({
            "bold": True,
            "align": "left",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#D9D9D9",
        })
        sub_section_fmt = workbook.add_format({
            "bold": True,
            "align": "left",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#F4F4F4",
        })
        sub_section2_fmt = workbook.add_format({
            "bold": True,
            "align": "left",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#F8F8F8",
        })
        sl_fmt = workbook.add_format({
            "align": "center",
            "valign": "vcenter",
            "border": 1,
        })
        text_fmt = workbook.add_format({
            "align": "left",
            "valign": "vcenter",
            "border": 1,
        })
        text_indent_fmt = workbook.add_format({
            "align": "left",
            "valign": "vcenter",
            "border": 1,
            "indent": 1,
        })
        amount_fmt = workbook.add_format({
            "align": "right",
            "valign": "vcenter",
            "border": 1,
            "num_format": "#,##0.00",
        })
        amount_bold_fmt = workbook.add_format({
            "bold": True,
            "align": "right",
            "valign": "vcenter",
            "border": 1,
            "num_format": "#,##0.00",
        })
        total_text_fmt = workbook.add_format({
            "bold": True,
            "align": "left",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#EAF2F8",
        })
        total_amount_fmt = workbook.add_format({
            "bold": True,
            "align": "right",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#EAF2F8",
            "num_format": "#,##0.00",
        })
        blank_total_fmt = workbook.add_format({
            "border": 1,
            "bg_color": "#EAF2F8",
        })
        blank_fmt = workbook.add_format({"border": 1})

        # Columns same professional layout as form report
        if show_prev:
            end_col = 3
            sheet.set_column("A:A", 8)
            sheet.set_column("B:B", 58)
            sheet.set_column("C:D", 22)
        else:
            end_col = 2
            sheet.set_column("A:A", 8)
            sheet.set_column("B:B", 58)
            sheet.set_column("C:C", 22)

        # Header with logo/company/user
        sheet.set_row(0, 28)
        sheet.set_row(1, 22)
        sheet.set_row(2, 20)

        # Insert company logo if available
        if self.company_id.logo:
            try:
                logo_data = base64.b64decode(self.company_id.logo)
                sheet.insert_image(
                    "A1",
                    "company_logo.png",
                    {
                        "image_data": io.BytesIO(logo_data),
                        "x_scale": 0.35,
                        "y_scale": 0.35,
                        "x_offset": 2,
                        "y_offset": 2,
                    },
                )
            except Exception:
                pass

        sheet.merge_range(0, 1, 0, end_col, data["company"].name, title_fmt)
        sheet.merge_range(1, 1, 1, end_col, _("Statement of Cash Flows"), title_fmt)
        sheet.merge_range(
            2,
            1,
            2,
            end_col,
            "%s through %s" % (data["date_from"], data["date_to"]),
            subtitle_fmt,
        )
        sheet.write(3, end_col - 1, _("User:"), info_fmt)
        sheet.write(3, end_col, data["user"].name, info_fmt)

        # Period header
        row = 5
        sheet.write(row, 0, "", period_header_fmt)
        sheet.write(row, 1, "", period_header_fmt)
        sheet.write(row, 2, "%s - %s" % (data["date_from"], data["date_to"]), period_header_fmt)
        if show_prev:
            sheet.write(row, 3, "%s - %s" % (previous["date_from"], previous["date_to"]), period_header_fmt)
        row += 1

        def write_section(title):
            nonlocal row
            sheet.merge_range(row, 0, row, end_col, "▼ " + title, section_fmt)
            row += 1

        def write_subsection(title, level=1):
            nonlocal row
            fmt = sub_section_fmt if level == 1 else sub_section2_fmt
            label = ("▼ " + title) if level == 1 else ("   ▼ " + title)
            sheet.merge_range(row, 0, row, end_col, label, fmt)
            row += 1

        def write_line(serial, label, current_amount, previous_amount=0.0):
            nonlocal row
            sheet.write(row, 0, serial if serial else "", sl_fmt)
            sheet.write(row, 1, label, text_indent_fmt if serial else text_fmt)
            sheet.write_number(row, 2, current_amount or 0.0, amount_fmt)
            if show_prev:
                sheet.write_number(row, 3, previous_amount or 0.0, amount_fmt)
            row += 1

        def write_total(label, current_amount, previous_amount=0.0):
            nonlocal row
            sheet.write(row, 0, "", blank_total_fmt)
            sheet.write(row, 1, label, total_text_fmt)
            sheet.write_number(row, 2, current_amount or 0.0, total_amount_fmt)
            if show_prev:
                sheet.write_number(row, 3, previous_amount or 0.0, total_amount_fmt)
            row += 1

        # Operating
        write_section(_("OPERATING ACTIVITIES"))
        write_line("", _("Net Income"), data["current"]["net_income"], previous["net_income"] if show_prev else 0.0)
        write_subsection(_("Adjustments to reconcile Net Income"), level=1)
        write_subsection(_("to net cash provided by operations:"), level=2)

        if data["operating_lines"]:
            for serial, line in enumerate(data["operating_lines"], start=1):
                label = ("%s %s" % (line["code"], line["name"])).strip()
                write_line(serial, label, line.get("amount", 0.0), line.get("previous_amount", 0.0))
        else:
            write_line("", _("No records"), 0.0, 0.0)

        write_total(
            _("Net cash provided by Operating Activities"),
            data["current"]["net_operating"],
            previous["net_operating"] if show_prev else 0.0,
        )

        # Investing
        write_section(_("INVESTING ACTIVITIES"))
        if data["investing_lines"]:
            for serial, line in enumerate(data["investing_lines"], start=1):
                label = ("%s %s" % (line["code"], line["name"])).strip()
                write_line(serial, label, line.get("amount", 0.0), line.get("previous_amount", 0.0))
        else:
            write_line("", _("No records"), 0.0, 0.0)

        write_total(
            _("Net cash provided by Investing Activities"),
            data["current"]["net_investing"],
            previous["net_investing"] if show_prev else 0.0,
        )

        # Financing
        write_section(_("FINANCING ACTIVITIES"))
        if data["financing_lines"]:
            for serial, line in enumerate(data["financing_lines"], start=1):
                label = ("%s %s" % (line["code"], line["name"])).strip()
                write_line(serial, label, line.get("amount", 0.0), line.get("previous_amount", 0.0))
        else:
            write_line("", _("No records"), 0.0, 0.0)

        write_total(
            _("Net cash provided by Financing Activities"),
            data["current"]["net_financing"],
            previous["net_financing"] if show_prev else 0.0,
        )
        write_total(
            _("Net cash increase for period"),
            data["current"]["net_cash_increase"],
            previous["net_cash_increase"] if show_prev else 0.0,
        )

        # Cash beginning/end rows
        sheet.write(row, 0, "", blank_fmt)
        sheet.write(row, 1, _("Cash at beginning of period"), workbook.add_format({
            "bold": True,
            "align": "left",
            "valign": "vcenter",
            "border": 1,
        }))
        sheet.write_number(row, 2, data["current"]["cash_beginning"] or 0.0, amount_bold_fmt)
        if show_prev:
            sheet.write_number(row, 3, previous["cash_beginning"] or 0.0, amount_bold_fmt)
        row += 1

        write_total(
            _("Cash at end of period"),
            data["current"]["cash_end"],
            previous["cash_end"] if show_prev else 0.0,
        )

        # Freeze/print
        sheet.freeze_panes(6, 0)
        sheet.repeat_rows(0, 5)

        workbook.close()
        output.seek(0)

        filename = "Cash_Flow_Statement_%s_%s.xlsx" % (self.date_from, self.date_to)
        self.write({
            "excel_file": base64.b64encode(output.read()),
            "excel_filename": filename,
        })

        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/?model=%s&id=%s&field=excel_file&filename_field=excel_filename&download=true" % (self._name, self.id),
            "target": "self",
        }
