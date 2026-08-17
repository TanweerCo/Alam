from odoo import api, SUPERUSER_ID


def post_init_hook(env):
    env['account.fiscal.year.period'].sudo().generate_missing_periods(years_back=5, years_forward=2)
