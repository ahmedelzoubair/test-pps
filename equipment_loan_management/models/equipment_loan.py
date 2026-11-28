from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date


class EquipmentLoan(models.Model):
    _name = 'equipment.loan'
    _description = 'Equipment Loan'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_out desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Reference', readonly=True, copy=False, default=lambda self: _('New'))
    employee_id = fields.Many2one(
        'hr.employee', required=True, tracking=True, check_company=True,
        default=lambda self: self.env.user.employee_id)
    item_id = fields.Many2one(
        'equipment.item', string='Equipment', required=True, tracking=True,
        domain=[('state', '=', 'available')])
    date_out = fields.Date(string='Loan Date', required=True, default=fields.Date.context_today)
    date_due = fields.Date(string='Due Date', required=True, tracking=True)
    date_returned = fields.Date(string='Return Date', readonly=True, copy=False, tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('returned', 'Returned'),
        ('cancelled', 'Cancelled'),
    ], string='Status', required=True, default='draft', copy=False, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    notes = fields.Text()
    days_overdue = fields.Integer(compute='_compute_overdue')
    is_overdue = fields.Boolean(string='Overdue', compute='_compute_overdue', search='_search_is_overdue')
    overdue_notified = fields.Boolean(default=False, copy=False)

    @api.depends('state', 'date_due', 'date_returned')
    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for loan in self:
            overdue = loan.state == 'confirmed' and loan.date_due and loan.date_due < today
            loan.is_overdue = bool(overdue)
            if overdue:
                loan.days_overdue = (today - loan.date_due).days
            elif loan.state == 'returned' and loan.date_returned and loan.date_due < loan.date_returned:
                # keep the delay visible after the return: days between due date and return date
                loan.days_overdue = (loan.date_returned - loan.date_due).days
            else:
                loan.days_overdue = 0

    def _search_is_overdue(self, operator, value):
        if operator not in ('=', '!='):
            raise UserError(_('Operation not supported'))
        today = fields.Date.context_today(self)
        if (operator == '=') == bool(value):
            return [('state', '=', 'confirmed'), ('date_due', '<', today)]
        return ['|', ('state', '!=', 'confirmed'), ('date_due', '>=', today)]

    @api.constrains('item_id', 'state')
    def _check_item_availability(self):
        for loan in self.filtered(lambda l: l.state == 'confirmed'):
            # sudo: the other loan can be hidden by the record rules (other department or company)
            if self.sudo().search_count([
                ('id', '!=', loan.id),
                ('item_id', '=', loan.item_id.id),
                ('state', '=', 'confirmed'),
            ], limit=1):
                raise ValidationError(_("%s is already on loan.", loan.item_id.display_name))

    @api.constrains('date_out', 'date_due', 'date_returned')
    def _check_dates(self):
        for loan in self:
            if loan.date_due <= loan.date_out:
                raise ValidationError(_("The due date must be after the loan date."))
            if loan.date_returned and loan.date_returned < loan.date_out:
                raise ValidationError(_("The return date cannot be before the loan date."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft' or vals.get('date_returned'):
                self._check_manager()
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('equipment.loan') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        if vals.keys() & {'state', 'date_returned'}:
            self._check_manager()
        if not self._is_manager() and any(loan.state != 'draft' for loan in self):
            raise UserError(_("You can only modify a loan while it is in draft."))
        if 'date_due' in vals and not self.env.su and any(loan.state != 'draft' for loan in self):
            raise UserError(_("The due date cannot be changed once the loan is confirmed."))
        if 'date_due' in vals:
            vals = {**vals, 'overdue_notified': False}
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_draft(self):
        if any(loan.state != 'draft' for loan in self):
            raise UserError(_("Only draft loans can be deleted."))

    def _is_manager(self):
        return self.env.su or self.env.user.has_group('equipment_loan_management.group_equipment_manager')

    def _check_manager(self):
        if not self._is_manager():
            raise AccessError(_("Only an Equipment Manager can change the status of a loan."))

    def action_confirm(self):
        self._check_manager()
        if any(loan.state != 'draft' for loan in self):
            raise UserError(_("Only draft loans can be confirmed."))
        self.write({'state': 'confirmed'})

    def action_cancel(self):
        self._check_manager()
        if any(loan.state not in ('draft', 'confirmed') for loan in self):
            raise UserError(_("Returned or cancelled loans cannot be cancelled."))
        self.write({'state': 'cancelled'})

    def action_open_return_wizard(self):
        self.ensure_one()
        self._check_manager()
        if self.state != 'confirmed':
            raise UserError(_("Only confirmed loans can be returned."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Return Equipment"),
            'res_model': 'equipment.loan.return.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    @api.model
    def _cron_notify_overdue(self, batch_size=200):
        today = fields.Date.context_today(self)
        domain = [('state', '=', 'confirmed'), ('date_due', '<', today), ('overdue_notified', '=', False)]
        loans = self.search(domain, limit=batch_size)
        for loan in loans:
            manager_user = loan.employee_id.parent_id.user_id
            if not manager_user.has_group('equipment_loan_management.group_equipment_manager'):
                manager_user = manager_user.browse()
            for user in loan.employee_id.user_id | manager_user:
                loan.activity_schedule(
                    'mail.mail_activity_data_todo',
                    date_deadline=today,
                    summary=_("Overdue: %(item)s was due on %(date)s",
                              item=loan.item_id.display_name, date=format_date(self.env, loan.date_due)),
                    user_id=user.id,
                )
        loans.overdue_notified = True
        self.env['ir.cron']._notify_progress(done=len(loans), remaining=self.search_count(domain))
