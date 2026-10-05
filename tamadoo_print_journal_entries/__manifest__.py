{
    'name': 'Print Journal Entries (PDF)',
    'version': '17.0.1.0.0',
    'category': 'Accounting',
    'summary': 'Print selected journal entries as a clean PDF report',
    'description': """
Print journal entries straight to a tidy PDF.

* Select one or more journal entries and use **Print → Journal Entries**.
* Each entry shows its header (date, journal, reference, partner) and a full
  debit / credit line table with totals.
* Works from any journal-entry list or form.
""",
    'author': 'Tamadoo',
    'website': 'mailto:tama.odoo@gmail.com',
    'maintainer': 'Sandi Gautama',
    'support': 'tama.odoo@gmail.com',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'report/journal_entries_report.xml',
    ],
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'auto_install': False,
}
