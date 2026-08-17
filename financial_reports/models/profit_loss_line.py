# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProfitLossLine(models.Model):
    _name = 'profit.loss.line'
    _description = 'Profit and Loss Line'
    _order = 'filter_id, sequence, id'

    filter_id = fields.Many2one('profit.loss.filter', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    sl_no = fields.Char(string='Sl No')
    line_type = fields.Selection([
        ('section', 'Heading'),
        ('account', 'Account'),
        ('total', 'Total'),
    ], default='account', required=True, index=True)
    account_id = fields.Many2one('account.account', string='Account', index=True)
    account_code = fields.Char(string='Account ID')
    account_name = fields.Char(string='Particulars')
    final_balance = fields.Monetary(string='Amount', currency_field='currency_id')
    display_balance = fields.Char(string='Amount', compute='_compute_display_balance')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.depends('line_type', 'final_balance', 'currency_id')
    def _compute_display_balance(self):
        for line in self:
            if line.line_type == 'section':
                line.display_balance = ''
            else:
                currency = line.currency_id or line.company_id.currency_id or line.env.company.currency_id
                line.display_balance = '%s %s' % (format(line.final_balance or 0.0, ',.2f'), currency.name or '')


    def action_open_general_ledger(self):
        """Open only this account's journal items for the selected P&L period.

        This is intentionally the same server-side act_window method used in the
        Trial Balance module. It does not use an HTML URL, so it opens in the
        same Odoo screen and the domain is applied reliably.
        """
        self.ensure_one()
        if not self.account_id or self.line_type != 'account':
            return False

        filter_rec = self.filter_id
        domain = [
            ('company_id', '=', filter_rec.company_id.id),
            ('account_id', '=', self.account_id.id),
            ('date', '>=', filter_rec.date_from),
            ('date', '<=', filter_rec.date_to),
            ('parent_state', '=', 'posted'),
        ]
        context = {
            'search_default_account_id': self.account_id.id,
            'default_account_id': self.account_id.id,
            'default_company_id': filter_rec.company_id.id,
            'create': False,
            'delete': False,
        }
        return {
            'name': 'General Ledger - %s %s' % (self.account_code or '', self.account_name or self.account_id.display_name),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move.line',
            'view_mode': 'tree,form',
            'domain': domain,
            'context': context,
            'target': 'current',
        }
