from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    year_close_journal_id = fields.Many2one(
        'account.journal',
        string='Year Closing Journal',
        domain="[('type', '=', 'general')]",
    )
    retained_earnings_account_id = fields.Many2one(
        'account.account',
        string='Retained Earnings Account',
        domain="[('deprecated', '=', False)]",
    )
    fiscal_year_start_month = fields.Selection(
        [(str(i), str(i)) for i in range(1, 13)],
        string='Fiscal Year Start Month',
        default='1',
        required=True,
    )
    fiscal_year_start_day = fields.Integer(
        string='Fiscal Year Start Day',
        default=1,
        required=True,
    )
    reopen_method = fields.Selection([
        ('reversal', 'Reverse Original Closing Entry'),
        ('adjustment_account', 'Use Fiscal Reopen Settlement Account'),
    ], string='Default Reopen Method', default='reversal', required=True)
    fiscal_reopen_adjustment_account_id = fields.Many2one(
        'account.account',
        string='Fiscal Reopen Settlement Account',
        domain="[('deprecated', '=', False), ('company_id', '=', id)]",
        help='Used when reopening a year without restoring every original P&L account. The old closing effect is moved through this settlement account for tracking.',
    )
    auto_generate_closing_draft = fields.Boolean(
        string='Auto Generate Year Closing Draft',
        help='If enabled, the scheduled action prepares a draft closing on the first day of a new fiscal year for the previous fiscal year.',
    )
    auto_post_closing_entry = fields.Boolean(
        string='Auto Post Year Closing Entry',
        help='Use carefully. Professional recommendation is to leave this disabled and post after review.',
    )
    auto_lock_after_post = fields.Boolean(
        string='Auto Lock Fiscal Year After Posting',
        help='When closing is posted, set fiscal year lock date to the closing period end date.',
    )
    enforce_immutable_posted = fields.Boolean(
        string='Protect Posted Entries in Closed Years',
        default=True,
        help='Prevents editing/deleting posted journal entries belonging to closed/locked fiscal years. Corrections should be done by reversal/adjustment entries.',
    )
