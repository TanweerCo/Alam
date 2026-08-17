from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

class CashFlowWizard(models.TransientModel):
    _name = 'account.cash.flow.wizard'
    _description = 'Cash Flow Report Wizard'

    date_from = fields.Date(string='Start Date', required=True)
    date_to = fields.Date(string='End Date', required=True)
    target_move = fields.Selection([
        ('posted', 'All Posted Entries'),
        ('all', 'All Entries'),
    ], string='Target Moves', required=True, default='posted')
    company_id = fields.Many2one('res.company', string='Company', required=True, default=lambda self: self.env.company)
    account_report_id = fields.Many2one('account.financial.report', string='Account Reports', required=True, 
                                        domain=[('name','ilike','Cash Flow')])

    def action_view_report(self):
        self.ensure_one()
        
        # 1. Define the primary context (for the main column)
        used_context = {
            'date_from': self.date_from.strftime('%Y-%m-%d'),
            'date_to': self.date_to.strftime('%Y-%m-%d'),
            'state': self.target_move,
            'journal_ids': False,
            'strict_range': True,
            'company_id': self.company_id.id,
        }
        
        # 2. Define the comparison context 
        comparison_context = used_context.copy() 

        # Prepare data in the format your existing financial report logic expects
        data = {
            'ids': self.ids,
            'model': self._name,
            'form': {
                'date_from': self.date_from,
                'date_to': self.date_to,
                'target_move': self.target_move,
                'account_report_id': (self.account_report_id.id, self.account_report_id.name),
                'enable_filter': True, # This flag triggers the error check
                'debit_credit': True, 
                'used_context': used_context,
                'comparison_context': comparison_context, 
                'label_filter': 'Previous Period', 
            }
        }
        
        # Trigger the HTML Report Action
        return self.env.ref('base_accounting_kit.action_report_cash_flow_html').report_action(self, data=data)