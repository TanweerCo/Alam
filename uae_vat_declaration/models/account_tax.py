from odoo import models, fields, api

class AccountTaxUpdate(models.Model):
    _inherit = "account.tax"

    description_in_arabic = fields.Char(string="Description in Arabic")
    type_tax_use = fields.Selection([
        ('sale', 'Sales'),
        ('purchase', 'Purchase'),
        ('none', 'None'),
    ], string="Tax Type")
    # number = fields.Integer(string='Number', required=False)

    TAX_MAP = {
        "5% DB": ("1b Standard Rated Supplies in Dubai", "ب التوريدات الخاضعة للنسبة الأساسية في دبي",  "sale"),
        "5% AD": ("1a Standard Rated Supplies in Abu Dhabi", "أ التوريدات الخاضعة للنسبة الأساسية في ابوظبي",  "sale"),
        "5% S": ("1c Standard Rated Supplies in Sharjah", "ج التوريدات الخاضعة للنسبة الأساسية في الشارقة",  "sale"),
        "5% A": ("1d Standard Rated Supplies in Ajman", "د التوريدات الخاضعة للنسبة الأساسية في عجمان",  "sale"),
        "5% UAQ": ("1e Standard Rated Supplies in Umm Al Quwain", "ه التوريدات الخاضعة للنسبة الأساسية في ام القوين",  "sale"),
        "5% RAK": ("1f Standard Rated Supplies in Ras Al Khaimah", "و التوريدات الخاضعة للنسبة الأساسية في رأس الخيمة",  "sale"),
        "5% F": ("1g Standard Rated Supplies in Fujairah", "ز التوريدات الخاضعة للنسبة الأساسية في الفجيرة",  "sale"),
        "5% - Tax Refunds": ("2 Tax Refunds provided to Tourists under the Tax Refunds for Tourists Scheme", "المبالغ التي تم ردها للسياح بناء علي نظام رد الضريبة للسياح",  "sale"),
        "5% - Reverse Charge Sale": ("3 Supplies subject to the reverse charge provisions", "تخضع التوريدات لأحكام الإحتساب العكسي",  "sale"),
        "5%  - Zero Rated": ("4 Zero Rated Supplies", "توريدات خاضعة للنسبة الصفرية",  "sale"),
        "0% Standard Exempt": ("5 Exempt Supplies", "التوريدات المعفاة",  "sale"),
        "5%  - Imported Goods": ("6 Goods imported into the UAE", "البضائع الواردة إلي الدولة",  "sale"),
        "5% - Adjustments": ("7 Adjustments to goods imported into the UAE", "تسوية علي البضائع المتوردة إالي دولة الإمارات العربية المتحدة",  "sale"),
        "5%": ("9 Standard Rated Expenses", "النفقات الخاضعة للنسبة الأساسية",  "purchase"),
        "5% - Reverse Charge Purchase": ("10 Supplies subject to the reverse charge provisions", "تخضع التوريدات لأحكام الإحتساب العكسي",  "purchase"),
    }

    @api.model
    def _update_or_create_tax(self):
        taxes = self.search([])
        tax_group = self.env['account.tax.group'].search([('name', '=', 'Standard Tax')], limit=1)

        if not tax_group:
            tax_group = self.env['account.tax.group'].create({"name": "Standard Tax"})

        existing_names = {tax.name: tax for tax in taxes}
        updated_names = set()

        for key, (desc, desc_ar, type_tax_use) in self.TAX_MAP.items():
            updated_names.add(key)
            if key in existing_names:
                tax = existing_names[key]
                tax.description = desc
                tax.description_in_arabic = desc_ar
                tax.type_tax_use = type_tax_use
            else:
                self.create({
                    "name": key,
                    "description": desc,
                    "description_in_arabic": desc_ar,
                    "type_tax_use": type_tax_use,
                    "tax_group_id": tax_group.id,
                })

        # Deactivate taxes not in TAX_MAP
        # for tax in taxes:
        #     if tax.name not in updated_names:
        #         tax.active = False



    def update_or_create_tax(self):
        taxes = self.search([])
        tax_group = self.env['account.tax.group'].search([('name', '=', 'Standard Tax')], limit=1)

        if not tax_group:
            tax_group = self.env['account.tax.group'].create({"name": "Standard Tax"})

        existing_names = {tax.name: tax for tax in taxes}
        updated_names = set()

        for key, (desc, desc_ar, number, type_tax_use) in self.TAX_MAP.items():
            updated_names.add(key)
            if key in existing_names:
                tax = existing_names[key]
                tax.description = desc
                tax.description_in_arabic = desc_ar
                tax.number = number
                tax.type_tax_use = type_tax_use
            else:
                self.create({
                    "name": key,
                    "description": desc,
                    "description_in_arabic": desc_ar,
                    "number": number,
                    "type_tax_use": type_tax_use,
                    "tax_group_id": tax_group.id,
                })

        # Deactivate taxes not in TAX_MAP
        for tax in taxes:
            if tax.name not in updated_names:
                tax.active = False


    @api.model
    def init(self):
        self._update_or_create_tax()
