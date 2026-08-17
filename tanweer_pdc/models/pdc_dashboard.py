# Expert PDC Dashboard extension
from odoo import api, fields, models, _
from datetime import date, timedelta

class PdcExecutiveDashboard(models.Model):
    _name = 'pdc.executive.dashboard'
    _description = 'PDC Executive Dashboard'

    name = fields.Char(default='PDC Control Center')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    date_from = fields.Date(default=lambda self: fields.Date.today().replace(day=1))
    date_to = fields.Date(default=fields.Date.today)

    receivable_value = fields.Monetary(compute='_compute_kpi')
    receivable_count = fields.Integer(compute='_compute_kpi')
    payable_value = fields.Monetary(compute='_compute_kpi')
    payable_count = fields.Integer(compute='_compute_kpi')
    net_position = fields.Monetary(compute='_compute_kpi')
    due_week_value = fields.Monetary(compute='_compute_kpi')
    due_week_count = fields.Integer(compute='_compute_kpi')
    overdue_value = fields.Monetary(compute='_compute_kpi')
    overdue_count = fields.Integer(compute='_compute_kpi')
    returned_value = fields.Monetary(compute='_compute_kpi')
    returned_count = fields.Integer(compute='_compute_kpi')
    hold_value = fields.Monetary(compute='_compute_kpi')
    hold_count = fields.Integer(compute='_compute_kpi')
    guarantee_value = fields.Monetary(compute='_compute_kpi')
    guarantee_count = fields.Integer(compute='_compute_kpi')
    registered_count = fields.Integer(compute='_compute_kpi')
    registered_value = fields.Monetary(compute='_compute_kpi')
    clearance_count = fields.Integer(compute='_compute_kpi')
    clearance_value = fields.Monetary(compute='_compute_kpi')
    cancelled_count = fields.Integer(compute='_compute_kpi')
    cancelled_value = fields.Monetary(compute='_compute_kpi')

    def _base_domain(self):
        self.ensure_one()
        dom = [('company_id','=',self.env.company.id)]
        if self.date_from:
            dom.append(('payment_date','>=',self.date_from))
        if self.date_to:
            dom.append(('payment_date','<=',self.date_to))
        return dom

    def _sum(self, dom):
        recs = self.env['pdc.wizard'].search(dom)
        return sum(recs.mapped('payment_amount')), len(recs)

    @api.depends('date_from','date_to')
    def _compute_kpi(self):
        today = fields.Date.today()
        week_to = today + timedelta(days=7)
        for rec in self:
            base = rec._base_domain()
            rec.receivable_value, rec.receivable_count = rec._sum(base + [('payment_type','=','receive_money')])
            rec.payable_value, rec.payable_count = rec._sum(base + [('payment_type','=','send_money')])
            rec.net_position = rec.receivable_value - rec.payable_value
            rec.due_week_value, rec.due_week_count = rec._sum(base + [('due_date','>=',today),('due_date','<=',week_to),('state','not in',['pass','cancel'])])
            rec.overdue_value, rec.overdue_count = rec._sum(base + [('due_date','<',today),('state','not in',['pass','cancel'])])
            rec.returned_value, rec.returned_count = rec._sum(base + [('state','=','returned')])
            rec.hold_value, rec.hold_count = rec._sum(base + [('state','=','hold')])
            rec.guarantee_value, rec.guarantee_count = rec._sum(base + [('payment_Cheque_Guarantee','=',True)])
            rec.registered_value, rec.registered_count = rec._sum(base + [('state','=','registered')])
            rec.clearance_value, rec.clearance_count = rec._sum(base + [('state','=','pass')])
            rec.cancelled_value, rec.cancelled_count = rec._sum(base + [('state','=','cancel')])

    @api.model
    def get_dashboard_action(self):
        dash = self.search([], limit=1)
        if not dash:
            dash = self.create({'name':'PDC Control Center'})
        return {
            'type': 'ir.actions.act_window',
            'name': _('PDC Control Center'),
            'res_model': 'pdc.executive.dashboard',
            'view_mode': 'form',
            'res_id': dash.id,
            'target': 'current',
        }

    def action_open_pdc(self):
        self.ensure_one()
        return {'type':'ir.actions.act_window','name':_('PDC Payments'),'res_model':'pdc.wizard','view_mode':'tree,form','domain':self._base_domain()}

    def action_open_receivable(self):
        action = self.action_open_pdc(); action['domain'] = self._base_domain()+[('payment_type','=','receive_money')]; return action
    def action_open_payable(self):
        action = self.action_open_pdc(); action['domain'] = self._base_domain()+[('payment_type','=','send_money')]; return action
    def action_open_overdue(self):
        action = self.action_open_pdc(); action['domain'] = self._base_domain()+[('due_date','<',fields.Date.today()),('state','not in',['pass','cancel'])]; return action
