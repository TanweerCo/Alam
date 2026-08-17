# -*- coding: utf-8 -*-
from odoo import models, fields, api


class TrialBalance2Line(models.Model):
    """Persistent rows shown in the Trial Balance 2 form.

    Two kinds of row:
    * Detail rows  (is_group=False) - one per account.move.line
    * Group rows   (is_group=True)  - one per account, carries that
                                      account's initial balance,
                                      current-period movement and ending
                                      balance. Rendered in bold.

    The whole list is rendered as an inline tree inside the filter
    record's form view. Server-side grouping is used because Odoo 17
    inline trees do not support runtime group-by.
    """
    _name = 'trial.balance.2.line'
    _description = 'Trial Balance 2 Line'
    _order = 'filter_id, sequence, id'
    _rec_name = 'move_name'

    filter_id = fields.Many2one(
        'trial.balance.2.filter',
        string='Filter',
        required=True,
        ondelete='cascade',
        index=True,
    )
    sequence = fields.Integer(string='Sequence', default=10)
    sl_no = fields.Char(string='Sl No')
    is_group = fields.Boolean(string='Group Header', default=False)
    line_type = fields.Selection([
        ('section', 'Section'),
        ('account', 'Account'),
        ('detail', 'Detail'),
        ('total', 'Total'),
    ], string='Line Type', default='detail', index=True)
    level = fields.Integer(string='Level', default=0)

    # Source links (only set on detail rows)
    move_line_id = fields.Many2one(
        'account.move.line', string='Journal Item', ondelete='cascade'
    )
    move_id = fields.Many2one('account.move', string='Journal Entry')
    move_name = fields.Char(string='Transaction ID')
    description = fields.Char(string='Description')
    move_date = fields.Date(string='Date')
    doc_type = fields.Selection(
        [('invoice', 'Customer Invoice'),
         ('refund', 'Customer Credit Note'),
         ('bill', 'Vendor Bill'),
         ('bill_refund', 'Vendor Refund'),
         ('payment', 'Payment'),
         ('entry', 'Journal Entry')],
        string='Type',
    )

    account_id = fields.Many2one(
        'account.account', string='Account', ondelete='cascade', index=True
    )
    account_code = fields.Char(string='Account ID')
    account_name = fields.Char(string='Account Name')

    partner_id = fields.Many2one('res.partner', string='Customer / Vendor')
    partner_code = fields.Char(
        string='Customer ID',
        compute='_compute_partner_code',
        store=True,
    )

    @api.depends('partner_id')
    def _compute_partner_code(self):
        for rec in self:
            rec.partner_code = str(rec.partner_id.id) if rec.partner_id else ''

    # Opening / closing balances for QuickBooks-style display.
    opening_balance = fields.Monetary(string='Opening Balance', currency_field='currency_id')
    closing_balance = fields.Monetary(string='Closing Balance', currency_field='currency_id')

    # Initial Balance = balance before Date From, split into Dr/Cr.
    initial_debit = fields.Monetary(string='Initial Debit', currency_field='currency_id')
    initial_credit = fields.Monetary(string='Initial Credit', currency_field='currency_id')

    # This Financial Year / selected period movement.
    debit = fields.Monetary(string='Debit', currency_field='currency_id')
    credit = fields.Monetary(string='Credit', currency_field='currency_id')

    # Ending Balance = Initial Balance + selected period movement, split into Dr/Cr.
    ending_debit = fields.Monetary(string='Ending Debit', currency_field='currency_id')
    ending_credit = fields.Monetary(string='Ending Credit', currency_field='currency_id')

    # Technical/net balance kept for compatibility with existing logic.
    balance = fields.Monetary(string='Balance', currency_field='currency_id')

    currency_id = fields.Many2one(
        'res.currency', string='Currency',
        default=lambda self: self.env.company.currency_id,
    )

    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company,
    )

    # Collapse state. True = row is hidden in the form. Group header rows
    # are always False (always visible). Detail rows start at True so the
    # report opens fully folded; the user clicks the chevron on a header
    # to expand its detail rows.
    is_collapsed = fields.Boolean(string='Collapsed', default=True)

    def action_open_source_document(self):
        """Detail-row drill-down: open the underlying invoice / payment /
        journal entry."""
        self.ensure_one()
        if self.is_group or not self.move_id:
            return False
        payment = self.move_id.payment_id
        if payment:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'account.payment',
                'res_id': payment.id,
                'view_mode': 'form',
                'target': 'current',
            }
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_open_general_ledger(self):
        """Open the selected account ledger for the same date range used in
        the Trial Balance. This is more useful than expanding journal rows
        inside the Trial Balance page.
        """
        self.ensure_one()
        if not self.account_id:
            return False

        filter_rec = self.filter_id
        domain = [
            ('account_id', '=', self.account_id.id),
            ('company_id', '=', filter_rec.company_id.id),
            ('date', '>=', filter_rec.date_from),
            ('date', '<=', filter_rec.date_to),
        ]
        if filter_rec.target_move == 'posted':
            domain.append(('parent_state', '=', 'posted'))
        else:
            domain.append(('parent_state', 'in', ('posted', 'draft')))

        context = {
            'search_default_account_id': self.account_id.id,
            'default_account_id': self.account_id.id,
            'default_company_id': filter_rec.company_id.id,
            'create': False,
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
