
from odoo import models, fields
from odoo.tools import image_data_uri
import base64
import html
import io
import xlsxwriter


class VendorStatementSummary(models.TransientModel):
    _name = "vendor.statement.summary"
    _description = "Vendor Statement Summary"

    date_from = fields.Date(string="Date From", required=True)
    date_to = fields.Date(string="Date To", required=True)

    report_type = fields.Selection(
        [
            ("summary", "Summary"),
            ("details", "Details"),
        ],
        string="Report Type",
        default="summary",
        required=True,
    )

    customer_mode = fields.Selection(
        [
            ("all", "All Vendors"),
            ("selected", "Selected Vendor"),
        ],
        string="Vendor Mode",
        default="all",
        required=True,
    )

    partner_id = fields.Many2one(
        "res.partner",
        string="Vendor",
        domain=[("supplier_rank", ">", 0)],
    )

    preview_html = fields.Html(
        string="Preview",
        readonly=True,
        sanitize=False,
    )

    excel_file = fields.Binary(string="Excel File", readonly=True)
    excel_filename = fields.Char(string="Excel Filename", readonly=True)

    def _safe(self, value):
        return html.escape(str(value or ""))

    def _money(self, value):
        return "{:,.2f}".format(value or 0.0)

    def _domain(self):
        self.ensure_one()

        payable_accounts = self.env['res.partner'].search([
            ('supplier_rank', '>', 0)
        ]).mapped('property_account_payable_id').ids

        domain = [
            ("parent_state", "=", "posted"),
            ("account_id", "in", payable_accounts),
            ("date", ">=", self.date_from),
            ("date", "<=", self.date_to),
            ("partner_id", "!=", False),
        ]

        if self.customer_mode == "selected" and self.partner_id:
            domain.append(("partner_id", "=", self.partner_id.id))

        return domain

    def _get_lines(self):
        self.ensure_one()
        return self.env["account.move.line"].search(
            self._domain(),
            order="partner_id,date,move_name,id",
        )

    def _prepare_data(self):
        self.ensure_one()
        partners = {}
        total_debit = 0.0
        total_credit = 0.0
        total_balance = 0.0

        for line in self._get_lines():
            partner = line.partner_id
            pid = partner.id
            if pid not in partners:
                partners[pid] = {
                    "partner_id": pid,
                    "partner_name": partner.display_name or "No Vendor",
                    "debit": 0.0,
                    "credit": 0.0,
                    "balance": 0.0,
                    "transactions": [],
                }

            balance = line.credit - line.debit
            partners[pid]["debit"] += line.debit
            partners[pid]["credit"] += line.credit
            partners[pid]["balance"] += balance
            partners[pid]["transactions"].append({
                "date": line.date,
                "due_date": line.date_maturity,
                "journal": line.journal_id.display_name or "",
                "entry": line.move_id.name or line.move_name or "",
                "label": line.name or "",
                "ref": line.move_id.ref or line.ref or "",
                "debit": line.debit,
                "credit": line.credit,
                "balance": balance,
            })

            total_debit += line.debit
            total_credit += line.credit
            total_balance += balance

        rows = sorted(partners.values(), key=lambda x: (x["partner_name"] or "").lower())
        return rows, {
            "debit": total_debit,
            "credit": total_credit,
            "balance": total_balance,
        }

    def _company_logo_uri(self):
        self.ensure_one()
        company = self.env.company
        if company.logo:
            return image_data_uri(company.logo)
        return ""

    def _build_report_header_html(self):
        self.ensure_one()
        company = self.env.company
        logo_uri = self._company_logo_uri()
        logo_html = f'<img src="{logo_uri}" class="company-logo"/>' if logo_uri else ''
        user_name = self.env.user.name or ''
        company_name = company.name or ''
        return f"""
            <div class="report-head">
                <div class="head-left">{logo_html}</div>
                <div class="head-center">
                    <div class="company-name">{self._safe(company_name)}</div>
                    <div class="report-name">Vendor Summary</div>
                    <div class="period">Period: {self._safe(self.date_from)} To {self._safe(self.date_to)}</div>
                </div>
                <div class="head-right">Printed By: {self._safe(user_name)}</div>
            </div>
        """

    def _build_summary_html(self, partners, totals):
        body = ""
        for serial, vals in enumerate(partners, start=1):
            body += f"""
                <tr>
                    <td class="serial">{serial}</td>
                    <td class="name-cell">{self._safe(vals["partner_name"])}</td>
                    <td class="num">{self._money(vals["debit"])}</td>
                    <td class="num">{self._money(vals["credit"])}</td>
                    <td class="num strong">{self._money(vals["balance"])}</td>
                </tr>
            """

        return f"""
            <table class="cs-table">
                <thead>
                    <tr>
                        <th class="serial">S.No</th>
                        <th>Vendor Summary</th>
                        <th class="num">Debit</th>
                        <th class="num">Credit</th>
                        <th class="num">Balance</th>
                    </tr>
                </thead>
                <tbody>{body}</tbody>
                <tfoot>
                    <tr>
                        <td></td>
                        <td>Total Vendor Statement</td>
                        <td class="num">{self._money(totals["debit"])}</td>
                        <td class="num">{self._money(totals["credit"])}</td>
                        <td class="num">{self._money(totals["balance"])}</td>
                    </tr>
                </tfoot>
            </table>
        """

    def _build_details_html(self, partners, totals, for_pdf=False):
        if for_pdf:
            return self._build_details_flat_html(partners, totals)
        body = ""

        for serial, vals in enumerate(partners, start=1):
            transaction_rows = ""
            for tr_serial, tr in enumerate(vals["transactions"], start=1):
                title = tr["entry"]
                if tr["label"]:
                    title += " - " + tr["label"]
                transaction_rows += f"""
                    <tr class="txn-line">
                        <td class="serial">{serial}.{tr_serial}</td>
                        <td class="txn-name">{self._safe(title)}</td>
                        <td>{self._safe(tr["date"])}</td>
                        <td>{self._safe(tr["due_date"])}</td>
                        <td>{self._safe(tr["journal"])}</td>
                        <td class="num">{self._money(tr["credit"] - tr["debit"])}</td>
                        <td class="num">{self._money(tr["balance"])}</td>
                    </tr>
                """

            body += f"""
                <tr class="partner-line">
                    <td colspan="7">
                        <details>
                            <summary>
                                <span class="partner-name">{self._safe(vals["partner_name"])}</span>
                                <span class="partner-amount">{self._money(vals["balance"])}</span>
                            </summary>

                            <table class="inner-table">
                                <thead>
                                    <tr>
                                        <th class="serial">S.No</th>
                                        <th>Journal Item</th>
                                        <th>Invoice Date</th>
                                        <th>Due Date</th>
                                        <th>Journal</th>
                                        <th class="num">Amount</th>
                                        <th class="num">Balance</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {transaction_rows}
                                </tbody>
                                <tfoot>
                                    <tr>
                                        <td></td>
                                        <td>Total {self._safe(vals["partner_name"])}</td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                        <td class="num">{self._money(vals["credit"] - vals["debit"])}</td>
                                        <td class="num">{self._money(vals["balance"])}</td>
                                    </tr>
                                </tfoot>
                            </table>
                        </details>
                    </td>
                </tr>
            """

        return f"""
            <table class="cs-table details-main">
                <thead>
                    <tr>
                        <th>Vendor Summary</th>
                        <th>Invoice Date</th>
                        <th>Due Date</th>
                        <th>Journal</th>
                        <th class="num">Amount</th>
                        <th class="num">Balance</th>
                    </tr>
                </thead>
                <tbody>{body}</tbody>
                <tfoot>
                    <tr>
                        <td></td>
                        <td>Total Vendor Summary</td>
                        <td></td>
                        <td></td>
                        <td></td>
                        <td class="num">{self._money(totals["credit"] - totals["debit"])}</td>
                        <td class="num">{self._money(totals["balance"])}</td>
                    </tr>
                </tfoot>
            </table>
        """

    def _build_details_flat_html(self, partners, totals):
        """Fully-expanded detail table for PDF (no collapsible <details>),
        so wkhtmltopdf prints every transaction row, matching the Excel."""
        body = ""
        for serial, vals in enumerate(partners, start=1):
            # Bold group header row for the partner
            body += f"""
                <tr class="grp-row">
                    <td class="serial">{serial}</td>
                    <td class="grp-name">{self._safe(vals["partner_name"])}</td>
                    <td></td>
                    <td></td>
                    <td></td>
                    <td class="num strong">{self._money(vals["debit"] - vals["credit"])}</td>
                    <td class="num strong">{self._money(vals["balance"])}</td>
                </tr>
            """
            for tr_serial, tr in enumerate(vals["transactions"], start=1):
                title = tr["entry"]
                if tr["label"]:
                    title += " - " + tr["label"]
                body += f"""
                    <tr class="txn-line">
                        <td class="serial">{serial}.{tr_serial}</td>
                        <td class="txn-name">{self._safe(title)}</td>
                        <td>{self._safe(tr["date"])}</td>
                        <td>{self._safe(tr["due_date"])}</td>
                        <td>{self._safe(tr["journal"])}</td>
                        <td class="num">{self._money(tr["debit"] - tr["credit"])}</td>
                        <td class="num">{self._money(tr["balance"])}</td>
                    </tr>
                """
            # Per-partner subtotal row
            body += f"""
                <tr class="sub-total">
                    <td></td>
                    <td>Total {self._safe(vals["partner_name"])}</td>
                    <td></td>
                    <td></td>
                    <td></td>
                    <td class="num">{self._money(vals["debit"] - vals["credit"])}</td>
                    <td class="num">{self._money(vals["balance"])}</td>
                </tr>
            """

        return f"""
            <table class="cs-table details-flat">
                <thead>
                    <tr>
                        <th class="serial">S.No</th>
                        <th>Vendor / Journal Item</th>
                        <th>Invoice Date</th>
                        <th>Due Date</th>
                        <th>Journal</th>
                        <th class="num">Amount</th>
                        <th class="num">Balance</th>
                    </tr>
                </thead>
                <tbody>{body}</tbody>
                <tfoot>
                    <tr>
                        <td></td>
                        <td>Total Vendor Summary</td>
                        <td></td>
                        <td></td>
                        <td></td>
                        <td class="num">{self._money(totals["debit"] - totals["credit"])}</td>
                        <td class="num">{self._money(totals["balance"])}</td>
                    </tr>
                </tfoot>
            </table>
        """

    def _build_html(self, for_pdf=False):
        self.ensure_one()
        partners, totals = self._prepare_data()
        table = (
            self._build_summary_html(partners, totals)
            if self.report_type == "summary"
            else self._build_details_html(partners, totals, for_pdf=for_pdf)
        )

        return f"""
            <div class="cs-page">
                <style>
                    .cs-page {{
                        background: #fff;
                        padding: 24px;
                        color: #111827;
                        font-family: Arial, sans-serif;
                        font-size: 12px;
                    }}
                    .cs-card {{
                        max-width: 980px;
                        margin: 0 auto;
                        border: 1px solid #d9dde3;
                        border-radius: 4px;
                        padding: 26px 30px;
                        background: white;
                    }}
                    .cs-title {{
                        text-align: center;
                        margin-bottom: 20px;
                    }}
                    .cs-title h2 {{
                        margin: 0 0 4px 0;
                        font-size: 18px;
                        font-weight: 700;
                    }}
                    .cs-title .period {{
                        font-size: 12px;
                        color: #374151;
                    }}
                    .report-head {{
                        display: table;
                        width: 100%;
                        margin-bottom: 22px;
                        min-height: 76px;
                    }}
                    .head-left, .head-center, .head-right {{
                        display: table-cell;
                        vertical-align: top;
                    }}
                    .head-left {{
                        width: 22%;
                        text-align: left;
                    }}
                    .head-center {{
                        width: 56%;
                        text-align: center;
                        padding-top: 4px;
                    }}
                    .head-right {{
                        width: 22%;
                        text-align: right;
                        font-size: 11px;
                        color: #374151;
                        padding-top: 5px;
                        white-space: nowrap;
                    }}
                    .company-logo {{
                        max-width: 120px;
                        max-height: 64px;
                        width: auto;
                        height: auto;
                        object-fit: contain;
                    }}
                    .company-name {{
                        font-size: 15px;
                        font-weight: 700;
                        margin-bottom: 18px;
                    }}
                    .report-name {{
                        font-size: 17px;
                        font-weight: 700;
                        margin-bottom: 4px;
                    }}
                    .period {{
                        font-size: 12px;
                        color: #374151;
                    }}
                    .serial {{
                        width: 44px;
                        text-align: center !important;
                        white-space: nowrap;
                    }}
                    .cs-table {{
                        width: 100%;
                        border-collapse: collapse;
                        font-size: 12px;
                    }}
                    .cs-table th {{
                        background: #f3f4f6;
                        border-bottom: 1px solid #cfd4dc;
                        padding: 8px 9px;
                        text-align: left;
                        font-weight: 700;
                    }}
                    .cs-table td {{
                        border-bottom: 1px solid #e5e7eb;
                        padding: 8px 9px;
                    }}
                    .cs-table tfoot td {{
                        background: #f3f4f6;
                        font-weight: 800;
                        border-top: 1px solid #cfd4dc;
                    }}
                    .num {{
                        text-align: right !important;
                        white-space: nowrap;
                    }}
                    .strong {{
                        font-weight: 700;
                    }}
                    .partner-line > td {{
                        padding: 0;
                    }}
                    details {{
                        width: 100%;
                    }}
                    summary {{
                        cursor: pointer;
                        list-style: none;
                        padding: 8px 9px;
                        color: #1f3556;
                        font-weight: 600;
                        display: flex;
                        justify-content: space-between;
                        border-bottom: 1px solid #e5e7eb;
                    }}
                    summary:before {{
                        content: "▸";
                        display: inline-block;
                        width: 18px;
                        color: #6b7280;
                    }}
                    details[open] summary:before {{
                        content: "▾";
                    }}
                    .partner-name {{
                        flex: 1;
                    }}
                    .partner-amount {{
                        min-width: 130px;
                        text-align: right;
                        color: #111827;
                        font-weight: 700;
                    }}
                    .inner-table {{
                        width: 100%;
                        border-collapse: collapse;
                        font-size: 11px;
                        margin: 0;
                    }}
                    .inner-table th {{
                        background: #f9fafb;
                        border-bottom: 1px solid #e5e7eb;
                        padding: 6px 8px;
                    }}
                    .inner-table td {{
                        border-bottom: 1px solid #edf0f2;
                        padding: 6px 8px;
                    }}
                    .inner-table tfoot td {{
                        background: #fafafa;
                        font-weight: 700;
                    }}
                    .txn-name {{
                        padding-left: 28px !important;
                        color: #006db2;
                    }}

                    .details-flat td, .details-flat th {{ border-bottom: 1px solid #e5e7eb; padding: 6px 8px; }}
                    .details-flat .grp-row td {{ background: #eef2f7; font-weight: 700; border-top: 1px solid #cfd4dc; }}
                    .details-flat .grp-name {{ font-weight: 700; }}
                    .details-flat .txn-name {{ padding-left: 22px !important; color: #006db2; }}
                    .details-flat .sub-total td {{ background: #f7f9fb; font-weight: 700; }}
                    @media print {{
                        details {{
                            display: block;
                        }}
                    }}
                </style>

                <div class="cs-card">
                    {self._build_report_header_html()}
                    {table}
                </div>
            </div>
        """

    def action_load_preview(self):
        self.ensure_one()
        self.write({
            "preview_html": self._build_html(),
            "excel_file": False,
            "excel_filename": False,
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": "vendor.statement.summary",
            "view_mode": "form",
            "res_id": self.id,
            "target": "current",
        }

    def action_print_pdf(self):
        self.ensure_one()
        self.write({"preview_html": self._build_html(for_pdf=True)})
        return self.env.ref("financial_reports.action_vs_pdf").report_action(self)

    def action_export_excel(self):
        self.ensure_one()
        partners, totals = self._prepare_data()
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet("Vendor Statement")

        company = self.env.company
        user_name = self.env.user.name or ""
        company_name = company.name or ""

        title_fmt = workbook.add_format({"bold": True, "font_size": 14, "align": "center", "valign": "vcenter"})
        company_fmt = workbook.add_format({"bold": True, "font_size": 13, "align": "center", "valign": "vcenter"})
        period_fmt = workbook.add_format({"font_size": 10, "align": "center"})
        printed_fmt = workbook.add_format({"font_size": 9, "align": "right", "valign": "top"})
        header_fmt = workbook.add_format({"bold": True, "bg_color": "#F3F4F6", "border": 1, "align": "center"})
        group_fmt = workbook.add_format({"bold": True, "border": 1})
        serial_fmt = workbook.add_format({"border": 1, "align": "center"})
        cell_fmt = workbook.add_format({"border": 1})
        money_fmt = workbook.add_format({"border": 1, "num_format": "#,##0.00"})
        total_fmt = workbook.add_format({"bold": True, "bg_color": "#F3F4F6", "border": 1, "num_format": "#,##0.00"})

        # Header same as PDF/preview: Logo - Company - Printed By
        sheet.set_row(0, 36)
        if company.logo:
            try:
                image_stream = io.BytesIO(base64.b64decode(company.logo))
                sheet.insert_image("A1", "company_logo.png", {
                    "image_data": image_stream,
                    "x_scale": 0.35,
                    "y_scale": 0.35,
                    "x_offset": 2,
                    "y_offset": 2,
                })
            except Exception:
                pass

        sheet.merge_range("B1:E1", company_name, company_fmt)
        sheet.write("F1", "Printed By: %s" % user_name, printed_fmt)
        sheet.merge_range("B2:E2", "Vendor Summary", title_fmt)
        sheet.merge_range("B3:E3", "Period: %s To %s" % (self.date_from, self.date_to), period_fmt)

        row = 5

        if self.report_type == "summary":
            headers = ["S.No", "Vendor Summary", "Debit", "Credit", "Balance"]
            for col, h in enumerate(headers):
                sheet.write(row, col, h, header_fmt)
            row += 1

            for serial, vals in enumerate(partners, start=1):
                sheet.write(row, 0, serial, serial_fmt)
                sheet.write(row, 1, vals["partner_name"], cell_fmt)
                sheet.write(row, 2, vals["debit"], money_fmt)
                sheet.write(row, 3, vals["credit"], money_fmt)
                sheet.write(row, 4, vals["balance"], money_fmt)
                row += 1

            sheet.write(row, 0, "", total_fmt)
            sheet.write(row, 1, "Total Vendor Statement", total_fmt)
            sheet.write(row, 2, totals["debit"], total_fmt)
            sheet.write(row, 3, totals["credit"], total_fmt)
            sheet.write(row, 4, totals["balance"], total_fmt)
            sheet.set_column("A:A", 8)
            sheet.set_column("B:B", 42)
            sheet.set_column("C:E", 16)

        else:
            headers = ["S.No", "Vendor / Journal Item", "Invoice Date", "Due Date", "Journal", "Amount", "Balance"]
            for col, h in enumerate(headers):
                sheet.write(row, col, h, header_fmt)
            row += 1

            for serial, vals in enumerate(partners, start=1):
                sheet.write(row, 0, serial, serial_fmt)
                sheet.write(row, 1, vals["partner_name"], group_fmt)
                sheet.write(row, 2, "", group_fmt)
                sheet.write(row, 3, "", group_fmt)
                sheet.write(row, 4, "", group_fmt)
                sheet.write(row, 5, vals["credit"] - vals["debit"], total_fmt)
                sheet.write(row, 6, vals["balance"], total_fmt)
                row += 1

                for tr_serial, tr in enumerate(vals["transactions"], start=1):
                    title = tr["entry"]
                    if tr["label"]:
                        title += " - " + tr["label"]
                    sheet.write(row, 0, "%s.%s" % (serial, tr_serial), serial_fmt)
                    sheet.write(row, 1, "    " + title, cell_fmt)
                    sheet.write(row, 2, str(tr["date"] or ""), cell_fmt)
                    sheet.write(row, 3, str(tr["due_date"] or ""), cell_fmt)
                    sheet.write(row, 4, tr["journal"], cell_fmt)
                    sheet.write(row, 5, tr["credit"] - tr["debit"], money_fmt)
                    sheet.write(row, 6, tr["balance"], money_fmt)
                    row += 1

                sheet.write(row, 0, "", total_fmt)
                sheet.write(row, 1, "Total " + vals["partner_name"], total_fmt)
                sheet.write(row, 2, "", total_fmt)
                sheet.write(row, 3, "", total_fmt)
                sheet.write(row, 4, "", total_fmt)
                sheet.write(row, 5, vals["credit"] - vals["debit"], total_fmt)
                sheet.write(row, 6, vals["balance"], total_fmt)
                row += 1

            sheet.write(row, 0, "", total_fmt)
            sheet.write(row, 1, "Total Vendor Statement", total_fmt)
            sheet.write(row, 2, "", total_fmt)
            sheet.write(row, 3, "", total_fmt)
            sheet.write(row, 4, "", total_fmt)
            sheet.write(row, 5, totals["credit"] - totals["debit"], total_fmt)
            sheet.write(row, 6, totals["balance"], total_fmt)
            sheet.set_column("A:A", 8)
            sheet.set_column("B:B", 50)
            sheet.set_column("C:D", 14)
            sheet.set_column("E:E", 22)
            sheet.set_column("F:G", 16)

        workbook.close()
        output.seek(0)

        self.write({
            "excel_file": base64.b64encode(output.read()),
            "excel_filename": "vendor_statement.xlsx",
        })

        # Direct download. This fixes the issue where clicking Export Excel only refreshes
        # the wizard and no file is downloaded.
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/?model=vendor.statement.summary&id=%s&field=excel_file&filename_field=excel_filename&download=true" % self.id,
            "target": "self",
        }
