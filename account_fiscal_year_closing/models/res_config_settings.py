from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    year_close_journal_id = fields.Many2one(related='company_id.year_close_journal_id', readonly=False)
    retained_earnings_account_id = fields.Many2one(related='company_id.retained_earnings_account_id', readonly=False)
    fiscal_year_start_month = fields.Selection(related='company_id.fiscal_year_start_month', readonly=False)
    fiscal_year_start_day = fields.Integer(related='company_id.fiscal_year_start_day', readonly=False)
    reopen_method = fields.Selection(related='company_id.reopen_method', readonly=False)
    fiscal_reopen_adjustment_account_id = fields.Many2one(related='company_id.fiscal_reopen_adjustment_account_id', readonly=False)
    auto_generate_closing_draft = fields.Boolean(related='company_id.auto_generate_closing_draft', readonly=False)
    auto_post_closing_entry = fields.Boolean(related='company_id.auto_post_closing_entry', readonly=False)
    auto_lock_after_post = fields.Boolean(related='company_id.auto_lock_after_post', readonly=False)
    enforce_immutable_posted = fields.Boolean(related='company_id.enforce_immutable_posted', readonly=False)
