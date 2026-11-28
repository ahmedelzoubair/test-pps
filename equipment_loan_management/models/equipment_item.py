from odoo import api, fields, models


class EquipmentItem(models.Model):
    _name = 'equipment.item'
    _description = 'Equipment Item'
    _inherit = ['mail.thread']
    _order = 'name'
    _rec_names_search = ['name', 'serial_number']

    name = fields.Char(required=True, tracking=True)
    serial_number = fields.Char(required=True, tracking=True)
    category_id = fields.Many2one('equipment.category', required=True, tracking=True)
    part_number = fields.Char()
    description = fields.Text()
    active = fields.Boolean(default=True)
    state = fields.Selection(
        [('available', 'Available'), ('on_loan', 'On Loan')],
        string='Status', compute='_compute_state', store=True, tracking=True)
    current_employee_id = fields.Many2one(
        'hr.employee', string='Current Holder', compute='_compute_state', store=True, tracking=True)
    loan_ids = fields.One2many('equipment.loan', 'item_id', string='Loans')
    loan_count = fields.Integer(compute='_compute_loan_count')

    _sql_constraints = [
        ('serial_number_unique', 'unique(serial_number)', 'Another item already uses this serial number.'),
    ]

    @api.depends('loan_ids.state', 'loan_ids.employee_id')
    def _compute_state(self):
        for item in self:
            loan = item.loan_ids.filtered(lambda l: l.state == 'confirmed')[:1]
            item.state = 'on_loan' if loan else 'available'
            item.current_employee_id = loan.employee_id

    def _compute_loan_count(self):
        counts = dict(self.env['equipment.loan']._read_group(
            [('item_id', 'in', self.ids)], ['item_id'], ['__count']))
        for item in self:
            item.loan_count = counts.get(item._origin, 0)

    def action_view_loans(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('equipment_loan_management.equipment_loan_action')
        action['domain'] = [('item_id', '=', self.id)]
        action['context'] = {'default_item_id': self.id}
        return action
