# -*- coding: utf-8 -*-

{
    'name': 'Petty Cash Manager',
    'version': '17.0.1.1',
    'summary': 'Manage petty cash requests, approvals, and accounting',
    'category': 'Accounting',
    'license': 'LGPL-3',

    'application': True,
    'installable': True,

    'depends': [
        'base',
        'account',
        'hr',
        'report_xlsx',
    ],

    'data': [
        # Data
        'data/sequence_views.xml',
        'data/paperformat.xml',

        # Security
        'security/petty_cash_security.xml',
        'security/ir.model.access.csv',
        'security/petty_cash_record_rules.xml',

        # Views
        'views/petty_cash_views.xml',
        'views/petty_card_form.xml',
        'views/payment.xml',
        'views/submited.xml',
        'views/petty_cach_request_form.xml',
        'views/petty_cash_dashboard_template.xml',
        'views/petty_cash_dashboard.xml',
        'views/petty_cash_category_views.xml',
        'views/petty_cash_ledger_report_view.xml',

        # Reports
        'report/pety_cash_template.xml',
        'report/petty_cash_action_report.xml',
        'report/petty_cash_submission_template.xml',
        'report/petty_cash_submission_action.xml',
        'report/petty_cash_payments_action.xml',
        'report/petty_cash_payments.xml',
        'report/pcmc_template_report.xml',
        'report/pcmc_action_report.xml',
        'report/petty_cash_ledger_report.xml',
    ],

    'assets': {
        'web.assets_backend': [
            # Dashboard
            'petty_cash_manager/static/src/js/petty_cash_dashboard.js',
            'petty_cash_manager/static/src/xml/petty_cash_dashboard.xml',
            'petty_cash_manager/static/src/scss/petty_cash_dashboard.scss',

            # Ledger Report
            'petty_cash_manager/static/src/js/petty_cash_ledger_report.js',
            'petty_cash_manager/static/src/xml/petty_cash_ledger_report.xml',
            'petty_cash_manager/static/src/scss/petty_cash_ledger_report.scss',
        ],
    },
}
