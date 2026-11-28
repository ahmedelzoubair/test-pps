from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    equipment_loan_count = fields.Integer(
        compute='_compute_equipment_loan_count',
        groups='equipment_loan_management.group_equipment_user')

    def _compute_equipment_loan_count(self):
        counts = dict(self.env['equipment.loan']._read_group(
            [('employee_id', 'in', self.ids), ('state', 'in', ('draft', 'confirmed'))],
            ['employee_id'], ['__count']))
        for employee in self:
            employee.equipment_loan_count = counts.get(employee._origin, 0)

    def action_view_equipment_loans(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('equipment_loan_management.equipment_loan_action')
        action['domain'] = [('employee_id', '=', self.id), ('state', 'in', ('draft', 'confirmed'))]
        action['context'] = {'default_employee_id': self.id}
        return action
