{'name': 'Professional Fiscal Year Closing', 'version': '17.0.3.0.0',
 'summary': 'Controlled fiscal years, closing, reopening by reversal or settlement account, audit tracking and retained earnings entries',
 'category': 'Accounting/Accounting', 'author': 'ChatGPT - Yamy Odoo', 'license': 'LGPL-3',
 'depends': ['account', 'mail'],
 'data': ['security/security.xml', 'security/ir.model.access.csv', 'data/ir_sequence.xml', 'data/ir_cron.xml',
          'views/res_config_settings_views.xml', 'views/account_fiscal_year_closing_views.xml',
          'wizard/fiscal_year_reopen_wizard_views.xml', 'views/menu_views.xml'], 'installable': True,
 'application': False, 'post_init_hook': 'post_init_hook'}
