# -*- coding: utf-8 -*-
{
    'name': 'Financial Reports',
    'version': '17.0.1.5.1',
    'summary': 'Combined financial reports (Customer/Vendor Statement, Balance Sheet, P&L, Cash Flow, Trial Balance) under Accounting > Reporting > Financial Reports',
    'category': 'Accounting/Reporting',
    'author': 'Custom',
    'license': 'LGPL-3',
    'depends': ['account', 'web', 'account_fiscal_year_closing'],

    'data': [
        # security first
        'security/ir.model.access.csv',
        'security/trial_balance_2_security.xml',

        # parent menu (must load before child menus)
        'views/financial_reports_menu.xml',

        # Customer Statement
        'views/customer_statement_views.xml',
        'report/customer_statement_report.xml',

        # Vendor Statement
        'views/vendor_statement_views.xml',
        'report/vendor_statement_report.xml',

        # Balance Sheet
        'views/balance_sheet_report_pdf.xml',
        'views/balance_sheet_report_views.xml',

        # Trial Balance 2 (views/action before menu)
        'views/trial_balance_2_views.xml',
        'report/trial_balance_2_report.xml',
        'views/trial_balance_2_menu.xml',

        # Profit and Loss (views/action before menu)
        'views/profit_loss_views.xml',
        'report/profit_loss_report.xml',
        'views/profit_loss_menu.xml',

        # Cash Flow (views/action before menu)
        'views/qb_cash_flow_statement_views.xml',
        'report/qb_cash_flow_statement_report.xml',
        'views/qb_cash_flow_menu_views.xml',

        # Account Statement
        'views/account_statement_views.xml',
        'report/account_statement_report.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'financial_reports/static/trial_balance_2/src/scss/trial_balance_2.scss',
            'financial_reports/static/profit_loss_17/src/scss/profit_loss.scss',
            'financial_reports/static/src/css/menu_parent_text_color.css',
        ],
    },

    'installable': True,
    'application': False,
}
