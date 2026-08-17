# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class AccountCashFlowReport(models.TransientModel):
    _name = "account.cash.flow.report"
    _description = "Cash Flow Statement Report"

    date_from = fields.Date(string='Start Date', required=True, 
                           default=lambda self: fields.Date.today().replace(day=1))
    date_to = fields.Date(string='End Date', required=True, 
                         default=fields.Date.today())
    target_move = fields.Selection([
        ('posted', 'Posted Entries'),
        ('all', 'All Entries')
    ], string='Target Moves', required=True, default='posted')
    company_id = fields.Many2one('res.company', string='Company', 
                                 default=lambda self: self.env.company)
    
    line_ids = fields.One2many('account.cash.flow.report.line', 
                               'report_id', string='Report Lines')

    @api.onchange('company_id')
    def _onchange_company_id(self):
        self._compute_report_balance()
    def _compute_account_balance(self, accounts):
        """Compute balance for accounts within date range"""
        if not accounts:
            return {}
            
        # Build domain for filtering
        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]
        
        if self.target_move == 'posted':
            domain.append(('move_id.state', '=', 'posted'))
        
        # Use the same query method as the PDF report for consistency
        self = self.with_context(
            date_from=self.date_from,
            date_to=self.date_to,
            state=self.target_move
        )
        
        mapping = {
            'balance': "COALESCE(SUM(debit),0) - COALESCE(SUM(credit), 0) as balance",
            'debit': "COALESCE(SUM(debit), 0) as debit",
            'credit': "COALESCE(SUM(credit), 0) as credit",
        }
        
        res = {}
        for account in accounts:
            res[account.id] = dict.fromkeys(mapping, 0.0)
        
        if accounts:
            tables, where_clause, where_params = self.env['account.move.line']._query_get()
            tables = tables.replace('"', '') if tables else "account_move_line"
            wheres = [""]
            if where_clause.strip():
                wheres.append(where_clause.strip())
            filters = " AND ".join(wheres)
            request = "SELECT account_id as id, " + ', '.join(mapping.values()) + \
                      " FROM " + tables + \
                      " WHERE account_id IN %s " + filters + \
                      " GROUP BY account_id"
            params = (tuple(accounts._ids),) + tuple(where_params)
            self.env.cr.execute(request, params)
            for row in self.env.cr.dictfetchall():
                res[row['id']] = row
                
        return res
    
    def _compute_net_profit(self):
        """Compute Net Profit from Profit & Loss children reports"""
        self.ensure_one()

        pl_report = self.env.ref(
            'account.account_financial_report_profitandloss0',
            raise_if_not_found=False
        )

        if not pl_report:
            return 0.0

        # get children of Profit & Loss
        pl_children = pl_report._get_children_by_order()

        res = self._compute_report_balance(pl_children)

        net_profit = 0.0
        for child in pl_children:
            net_profit += res.get(child.id, {}).get('balance', 0.0) * int(child.sign or 1)

        # apply root sign
        net_profit *= int(pl_report.sign or 1)

        return net_profit




    def _compute_report_balance(self, reports):
        """Compute balances for financial report structure - matches PDF logic"""
        res = {}
        fields_list = ['credit', 'debit', 'balance']
        
        for report in reports:
            if report.id in res:
                continue
            res[report.id] = dict((fn, 0.0) for fn in fields_list)
            
            if report.type == 'accounts':
                # it's the sum of credit or debit from parent
                res2 = self._compute_report_balance(report.parent_id)
                for key, value in res2.items():
                    # Get references to cash in/out report types
                    cash_in_operation = self.env.ref('base_accounting_kit.cash_in_from_operation0', raise_if_not_found=False)
                    cash_out_operation = self.env.ref('base_accounting_kit.cash_out_operation1', raise_if_not_found=False)
                    cash_in_financial = self.env.ref('base_accounting_kit.cash_in_financial0', raise_if_not_found=False)
                    cash_out_financial = self.env.ref('base_accounting_kit.cash_out_financial1', raise_if_not_found=False)
                    cash_in_investing = self.env.ref('base_accounting_kit.cash_in_investing0', raise_if_not_found=False)
                    cash_out_investing = self.env.ref('base_accounting_kit.cash_out_investing1', raise_if_not_found=False)
                    
                    if (report == cash_in_operation or report == cash_in_financial or report == cash_in_investing):
                        res[report.id]['debit'] += value['debit']
                        res[report.id]['balance'] += value['debit']
                    elif (report == cash_out_operation or report == cash_out_financial or report == cash_out_investing):
                        res[report.id]['credit'] += value['credit']
                        res[report.id]['balance'] += -(value['credit'])
                        
            elif report.type == 'account_type':
                # it's the sum the leaf accounts with such an account type
                accounts = self.env['account.account'].search(
                    [('account_type', 'in', report.account_type_ids.ids)])
                res[report.id]['account'] = self._compute_account_balance(accounts)
                for value in res[report.id]['account'].values():
                    for field in fields_list:
                        res[report.id][field] += value.get(field)
                        
            elif report.type == 'account_report' and report.account_report_id:
                # it's the amount of the linked
                res[report.id]['account'] = self._compute_account_balance(report.account_ids)
                for value in res[report.id]['account'].values():
                    for field in fields_list:
                        res[report.id][field] += value.get(field)
                        
            elif report.type == 'sum':
                # it's the sum of the linked accounts
                res[report.id]['account'] = self._compute_account_balance(report.account_ids)
                for values in res[report.id]['account'].values():
                    for field in fields_list:
                        res[report.id][field] += values.get(field)
                        
        return res

    def action_generate_report(self):
        """Generate the cash flow report lines - matches PDF structure exactly"""
        self.ensure_one()
        
        # Clear existing lines
        self.line_ids.unlink()
        # --------------------------------------------------
        # Net Profit (FIRST LINE)
        # --------------------------------------------------
        net_profit = self._compute_net_profit()

        sequence = 0
        line_vals_list = []

        sequence += 10
        line_vals_list.append({
            'report_id': self.id,
            'name': _('Net Profit'),
            'debit': net_profit if net_profit > 0 else 0.0,
            'credit': abs(net_profit) if net_profit < 0 else 0.0,
            'balance': net_profit,
            'level': 1,
            'sequence': sequence,
            'is_total': True,
            'report_type': 'net_profit',
        })

        
        # Get the main cash flow report
        account_report = self.env['account.financial.report'].search(
            [('name', '=', 'Cash Flow Statement')], limit=1)
        
        if not account_report:
            raise UserError(_("Cash Flow Statement report structure not found. "
                            "Please check your financial reports configuration."))
        
        child_reports = account_report._get_children_by_order()
        res = self._compute_report_balance(child_reports)
        
        for report in child_reports:
            sequence += 10
            
            # Create main report line (Operations, Investing, Financing)
            line_vals = {
                'report_id': self.id,
                'name': report.name,
                'debit': res[report.id]['debit'],
                'credit': res[report.id]['credit'],
                'balance': res[report.id]['balance'] * int(report.sign),
                'level': bool(report.style_overwrite) and int(report.style_overwrite) or report.level,
                'sequence': sequence,
                'is_total': report.type == 'sum',
                'report_type': report.type,
            }
            line_vals_list.append(line_vals)
            
            # Add account details if display_detail is not 'no_detail'
            if report.display_detail != 'no_detail' and res[report.id].get('account'):
                sub_lines = []
                for account_id, value in res[report.id]['account'].items():
                    # Check if account has any movement
                    flag = False
                    account = self.env['account.account'].browse(account_id)
                    
                    if not account.company_id.currency_id.is_zero(value['debit']) or \
                       not account.company_id.currency_id.is_zero(value['credit']) or \
                       not account.company_id.currency_id.is_zero(value['balance']):
                        flag = True
                    
                    if flag:
                        sequence += 1
                        account_vals = {
                            'report_id': self.id,
                            'name': f"{account.code} {account.name}",
                            'debit': value['debit'],
                            'credit': value['credit'],
                            'balance': value['balance'] * int(report.sign),
                            'level': report.display_detail == 'detail_with_hierarchy' and 4 or 3,
                            'sequence': sequence,
                            'is_total': False,
                            'report_type': 'account',
                        }
                        sub_lines.append(account_vals)
                
                # Sort account lines by name
                sub_lines = sorted(sub_lines, key=lambda x: x['name'])
                line_vals_list.extend(sub_lines)
        
        # Bulk create all lines
        self.env['account.cash.flow.report.line'].create(line_vals_list)
        
        # Return action to show the form view with results
        return {
            'name': _('Cash Flow Statement'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.cash.flow.report',
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'current',
        }
    
    def action_print_pdf(self):
        """Print the PDF report"""
        self.ensure_one()
        
        # Prepare data for PDF report
        data = {
            'form': {
                'date_from': self.date_from,
                'date_to': self.date_to,
                'target_move': self.target_move,
                'company_id': self.company_id.id,
                'account_report_id': [self.env.ref('base_accounting_kit.account_financial_report_cash_flow0').id],
                'enable_filter': False,
                'debit_credit': True,
                'used_context': {
                    'date_from': self.date_from,
                    'date_to': self.date_to,
                    'state': self.target_move,
                    'company_id': self.company_id.id,
                }
            }
        }
        
        return self.env.ref('base_accounting_kit.action_report_cash_flow').report_action(self, data=data)


class AccountCashFlowReportLine(models.TransientModel):
    _name = "account.cash.flow.report.line"
    _description = "Cash Flow Report Line"
    _order = "sequence, id"

    report_id = fields.Many2one('account.cash.flow.report', 
                               string='Report', required=True, 
                               ondelete='cascade')
    name = fields.Char(string='Description', required=True)
    debit = fields.Monetary(string='Cash In', currency_field='currency_id')
    credit = fields.Monetary(string='Cash Out', currency_field='currency_id')
    balance = fields.Monetary(string='Balance', currency_field='currency_id')
    level = fields.Integer(string='Level', default=0)
    sequence = fields.Integer(string='Sequence', default=10)
    is_total = fields.Boolean(string='Is Total Line')
    report_type = fields.Char(string='Report Type')
    currency_id = fields.Many2one('res.currency', 
                                  related='report_id.company_id.currency_id',
                                  string='Currency')