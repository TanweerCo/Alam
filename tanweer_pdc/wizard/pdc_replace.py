from odoo import models, fields, api

class PDCReplaceWizard(models.TransientModel):
    _name = 'pdc.replace.wizard'
    _description = 'PDC Replacement Wizard'

    replace_type = fields.Selection([
        ('cash', 'Replace with Cash'),
        ('transfer', 'Replace with Bank Transfer'),
        ('new_check', 'Replace with New Check'),
    ], required=True, string="Replacement Type")
    journal_id = fields.Many2one(
        'account.journal',
        string="Payment Journal",
        tracking=True,
        required=True,
    )
    replacement_move_id = fields.Many2one('account.move', string='Replacement Journal Entry')
    pdc_id = fields.Many2one('pdc.wizard', required=True)

    def action_create_cash_payment(self):
        self.ensure_one()
        if self.pdc_id.payment_type == 'receive_money':
            payment_t = 'inbound'
        else:
            payment_t = 'outbound'

        self.pdc_id.action_check_reverse()
        if self.replace_type == "new_check":
            return {
                'type': 'ir.actions.act_window',
                'name': 'Register Payment',
                'res_model': 'pdc.wizard',
                'view_mode': 'form',
                'target': 'new',
                'context': {
                    'default_payment_type': self.pdc_id.payment_type ,
                    'default_partner_id': self.pdc_id.partner_id.id,
                    'default_payment_amount': self.pdc_id.payment_amount,
                    'default_journal_id': self.journal_id.id,
                    'default_currency_id': self.pdc_id.currency_id.id,
                    'default_copied_pdc_id': self.pdc_id.id,
                    'default_bank_id': self.pdc_id.bank_id.id,
                    'default_memo': f"Replacement of PDC: {self.pdc_id.name} - No {self.pdc_id.reference}",
                },
            }
        else:
            return {
                'type': 'ir.actions.act_window',
                'name': 'Register Payment',
                'res_model': 'account.payment',
                'view_mode': 'form',
                'target': 'new',
                'context': {
                    'default_payment_type': payment_t,
                    'default_partner_id': self.pdc_id.partner_id.id,
                    'default_amount': self.pdc_id.payment_amount,
                    'default_journal_id': self.journal_id.id,
                    'default_currency_id': self.pdc_id.currency_id.id,
                    'default_ref': f"Replacement of PDC: {self.pdc_id.name} - No {self.pdc_id.reference}",
                },
            }
