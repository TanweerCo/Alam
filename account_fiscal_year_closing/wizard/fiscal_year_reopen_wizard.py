from odoo import fields, models, _
from odoo.exceptions import UserError


class AccountFiscalYearReopenWizard(models.TransientModel):
    _name = 'account.fiscal.year.reopen.wizard'
    _description = 'Fiscal Year Reopen Wizard'

    closing_id = fields.Many2one('account.fiscal.year.closing', required=True)
    reason = fields.Text(required=True, string='Reopen Reason')
    company_id = fields.Many2one(related='closing_id.company_id', readonly=True)

    # Compatibility fields: older views/context may still pass these defaults.
    # The new reopen flow ignores them and never creates reversal/adjustment entries.
    reopen_method = fields.Selection([
        ('reversal', 'Create Reversal Journal Entry'),
        ('adjustment_account', 'Use Fiscal Reopen Settlement Account'),
    ], default='reversal')
    adjustment_account_id = fields.Many2one('account.account')

    confirm_reopen = fields.Boolean(
        string='I understand this will reopen the year without creating any reversal/adjustment journal. The same closing journal will be updated when I reclose.'
    )

    def action_confirm(self):
        self.ensure_one()
        if not self.confirm_reopen:
            raise UserError(_('Please confirm that you understand the reopen approach.'))
        self.closing_id.action_reopen(self.reason)
        return {'type': 'ir.actions.act_window_close'}
