{
    'name': 'UAE TAX',
    'version': '1.2',
    'sequence': -10000,
    'category': 'Accounting',
    'summary': 'Manage VAT Declarations for UAE',
    'description': """
This module allows you to manage and file VAT Declarations for the UAE.
It includes:
- VAT Declaration form
- Calculation of VAT on sales and expenses
- Summary of VAT due
    """,
    'depends': ['base', 'account','l10n_ae','report_xlsx'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/vat_declaration_sequence.xml',
        'data/vat_registration_sequence.xml',
        'data/corporate_tax_sequance.xml',
        'data/cron_job.xml',
        'data/send_company_license_mail.xml',
        'views/vat_declaration_views.xml',
        'views/vat_registration_views.xml',
        'views/authorised_signatory.xml',
        'views/corporate_tax.xml',
        'views/res_company.xml',
        'views/account_tax.xml',
        'report/report_vat_declaration_pdf.xml',
        'report/vat_report_action.xml',
        'report/vat_report.xml',
        'report/corporit_tax_action.xml',
        'report/corporit_tax_report.xml',
        'report/vat_report_action.xml',
        'report/vat_report.xml',

    ],
    'demo': [
        'demo/vat_declaration_demo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'uae_vat_declaration/static/src/css/line.css',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
    # 'post_init_hook': 'create_demo_data',
}