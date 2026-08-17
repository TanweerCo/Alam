# Copyright (C) Softhealer Technologies.
{
    "name": "Post Dated Cheque Management - Community Edition",
    "author": "Softhealer Technologies",
    "website": "https://www.softhealer.com",
    "support": "support@softhealer.com",
    "category": "Accounting",
    "license": "OPL-1",
    "summary": "Post Dated Cheque Management, Manage Post Dated Cheque App, View Vendor Invoice PDC , List Of Customer PDC Payment, Track Client PDC Process, Register Vendor Post Dated Cheque Module, Print VendorPDC Report, Print Client PDC Report Odoo.",
    "description": """In Invoice/Bill, a post-dated cheque is a cheque written by the customer/vendor (payer) for a date in the future. Whether a post-dated cheque may be cashed or deposited before the date written on it depends on the country. Currently, odoo does not provide any kind of feature to manage post-dated cheque. That why we make this module, it will help to manage a post-dated cheque with an accounting journal entries. This module provides a feature to Register PDC Cheque in an account. This module allows to manage postdated cheque for the customer as well vendors, you can easily track/move to a different state of cheque like new, registered, return, deposit, bounce, done. We have taken care of all states with accounting journal entries, You can easily list filter cheque with different states. We have also made simple pdf reports.""",
    "version": "17.0.3.0.0",
    "depends": [
        "account","base","crm"
        ,"base_accounting_kit"
    ],
    "data": [
        "data/account_data.xml",
        "data/journal_default.xml",
        "data/cron_scheduler_cust.xml", 
        "data/cron_scheduler_ven.xml",
        "data/mail_template.xml",
        "data/cron_job_create_check_notification.xml",
        "security/ir.model.access.csv",

        # "wizard/payment_partial_wiz.xml",
        # "wizard/pdc_multi_action.xml",
        "views/views.xml",
        "views/server_multi_action.xml",
        "views/account_payment.xml",
        "views/report_pdc_payment.xml",
        "report/payment_report.xml",
        "report/pdc_report.xml",
        "views/res_config_settings_views.xml",
        "views/pdc_dashboard_views.xml",
        "views/pdc_report_actions.xml",
        "wizard/pdc_payment_wizard.xml",
        'wizard/pdc_replace_wizard_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'tanweer_pdc/static/src/scss/pdc_dashboard.scss',
        ],
    },
    "images": ['static/description/background.png'],
    "application": True,
    "auto_install": False,
    "installable": True,
    "price": 500,
    "currency": "EUR",
    # "post_init_hook": "post_init_hook",
}