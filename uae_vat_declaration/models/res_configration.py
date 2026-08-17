from odoo import fields,models,api,_


class ResCompany(models.Model):
    _inherit = 'res.company'

    dubai_tax = fields.Many2one('account.tax', string="Dubai Tax")
    abudhabi_tax = fields.Many2one('account.tax', string="AbuDhabi Tax")
    sharjah_tax = fields.Many2one('account.tax', string="Sharjah Tax")
    ajman_tax = fields.Many2one('account.tax', string="Ajman Tax")
    umm_al_quwain_tax = fields.Many2one('account.tax', string="Umm Al Quwain Tax")
    ras_alkhaimah_tax = fields.Many2one('account.tax', string="Ras AlKhaimah Tax")
    fujairah_tax = fields.Many2one('account.tax', string="Fujairah Tax")

    tax_refunds = fields.Many2one('account.tax', string="Tax Refunds")
    reverse_charge_sale = fields.Many2one('account.tax', string="Reverse Charge Sale")
    zero_rated = fields.Many2one('account.tax', string="Zero Rated")
    exempt_supplies = fields.Many2one('account.tax', string="Exempt Supplies")
    imported_goods = fields.Many2one('account.tax', string="Imported Goods")
    adjustments = fields.Many2one('account.tax', string="Adjustments")
    standard_rated_expenses = fields.Many2one('account.tax', string="Standard Reduced Expenses")
    reverse_charge_purchase = fields.Many2one('account.tax', string="Reverse Charge Purchase")


class ResConfigration(models.TransientModel):
    _inherit = 'res.config.settings'

    dubai_tax = fields.Many2one('account.tax', string="Dubai Tax", related='company_id.dubai_tax', readonly=False)
    abudhabi_tax = fields.Many2one('account.tax', string="AbuDhabi Tax", related='company_id.abudhabi_tax', readonly=False)
    sharjah_tax = fields.Many2one('account.tax', string="Sharjah Tax", related='company_id.sharjah_tax', readonly=False)
    ajman_tax = fields.Many2one('account.tax', string="Ajman Tax", related='company_id.ajman_tax', readonly=False)
    umm_al_quwain_tax = fields.Many2one('account.tax', string="Umm Al Quwain Tax", related='company_id.umm_al_quwain_tax', readonly=False)
    ras_alkhaimah_tax = fields.Many2one('account.tax', string="Ras AlKhaimah Tax", related='company_id.ras_alkhaimah_tax', readonly=False)
    fujairah_tax = fields.Many2one('account.tax', string="Fujairah Tax", related='company_id.fujairah_tax', readonly=False)

    tax_refunds = fields.Many2one('account.tax', string="Tax Refunds", related='company_id.tax_refunds', readonly=False)
    reverse_charge_sale = fields.Many2one('account.tax', string="Reverse Charge Sale", related='company_id.reverse_charge_sale', readonly=False)
    zero_rated = fields.Many2one('account.tax', string="Zero Rated", related='company_id.zero_rated', readonly=False)
    exempt_supplies = fields.Many2one('account.tax', string="Exempt Supplies", related='company_id.exempt_supplies', readonly=False)
    imported_goods = fields.Many2one('account.tax', string="Imported Goods", related='company_id.imported_goods', readonly=False)
    adjustments = fields.Many2one('account.tax', string="Adjustments", related='company_id.adjustments', readonly=False)
    standard_rated_expenses = fields.Many2one('account.tax', string="Standard Reduced Expenses", related='company_id.standard_rated_expenses', readonly=False)
    reverse_charge_purchase = fields.Many2one('account.tax', string="Reverse Charge Purchase", related='company_id.reverse_charge_purchase', readonly=False)


