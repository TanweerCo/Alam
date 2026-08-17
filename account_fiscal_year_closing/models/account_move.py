from odoo import models, fields, _
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    is_fiscal_year_closing = fields.Boolean(
        string='Fiscal Year Closing Entry',
        copy=False,
        index=True,
        readonly=True,
        help='Technical flag used by financial reports to exclude year-end closing entries from operating activity.'
    )
    fiscal_year_closing_id = fields.Many2one(
        'account.fiscal.year.closing',
        string='Fiscal Year Closing',
        copy=False,
        readonly=True,
        index=True,
    )

    def _fy_closing_closed_record_for_date(self, company, move_date):
        if self.env.context.get('allow_fiscal_year_closing_update'):
            return self.env['account.fiscal.year.closing']
        if not company or not move_date:
            return self.env['account.fiscal.year.closing']
        return self.env['account.fiscal.year.closing'].sudo().search([
            ('company_id', '=', company.id),
            ('date_from', '<=', move_date),
            ('date_to', '>=', move_date),
            ('state', 'in', ['closed', 'locked', 'reclosed']),
            ('immutable_posted', '=', True),
        ], limit=1)

    def _fy_closing_closed_records_for_move(self):
        self.ensure_one()
        if self.env.context.get('allow_fiscal_year_closing_update'):
            return self.env['account.fiscal.year.closing']
        company = self.company_id
        if self.state != 'posted' or not self.date:
            return self.env['account.fiscal.year.closing']
        return self._fy_closing_closed_record_for_date(company, self.date)

    def action_post(self):
        if not self.env.context.get('allow_fiscal_year_closing_update'):
            for move in self:
                closed = move._fy_closing_closed_record_for_date(move.company_id, move.date)
                if closed:
                    raise UserError(_(
                        'You cannot post an entry dated inside a closed fiscal year (%s). '
                        'Reopen the fiscal year first, or create the entry through the fiscal closing workflow.'
                    ) % closed.fiscal_year_id.display_name)
        return super().action_post()

    def write(self, vals):
        safe_fields = {
            'message_follower_ids', 'message_ids', 'activity_ids', 'activity_state',
            'activity_user_id', 'activity_type_id', 'activity_date_deadline',
            'access_token', 'needed_terms', 'invoice_pdf_report_id', 'is_move_sent',
        }
        protected_vals = set(vals) - safe_fields
        if protected_vals and not self.env.context.get('allow_fiscal_year_closing_update'):
            for move in self:
                if move._fy_closing_closed_records_for_move():
                    raise UserError(_(
                        'This posted entry belongs to a closed fiscal year and cannot be modified. '
                        'Create a reversal or adjustment entry instead. Entry: %s'
                    ) % (move.display_name,))
        return super().write(vals)

    def unlink(self):
        if not self.env.context.get('allow_fiscal_year_closing_update'):
            for move in self:
                if move._fy_closing_closed_records_for_move():
                    raise UserError(_(
                        'This posted entry belongs to a closed fiscal year and cannot be deleted. '
                        'Create a reversal or adjustment entry instead. Entry: %s'
                    ) % (move.display_name,))
        return super().unlink()


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    is_fiscal_year_closing = fields.Boolean(
        related='move_id.is_fiscal_year_closing',
        store=True,
        index=True,
        readonly=True,
    )

    def _fy_protected_line(self):
        self.ensure_one()
        if self.env.context.get('allow_fiscal_year_closing_update'):
            return False
        move = self.move_id
        return bool(move and move._fy_closing_closed_records_for_move())

    def write(self, vals):
        if vals and not self.env.context.get('allow_fiscal_year_closing_update'):
            safe_fields = {'message_follower_ids', 'message_ids'}
            if set(vals) - safe_fields:
                for line in self:
                    if line._fy_protected_line():
                        raise UserError(_(
                            'This journal item belongs to a posted entry in a closed fiscal year and cannot be modified. '
                            'Create a reversal or adjustment entry instead.'
                        ))
        return super().write(vals)

    def unlink(self):
        if not self.env.context.get('allow_fiscal_year_closing_update'):
            for line in self:
                if line._fy_protected_line():
                    raise UserError(_(
                        'This journal item belongs to a posted entry in a closed fiscal year and cannot be deleted. '
                        'Create a reversal or adjustment entry instead.'
                    ))
        return super().unlink()
