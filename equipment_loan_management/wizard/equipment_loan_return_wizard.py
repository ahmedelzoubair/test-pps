from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html


class EquipmentLoanReturnWizard(models.TransientModel):
    _name = 'equipment.loan.return.wizard'
    _description = 'Equipment Loan Return'

    loan_id = fields.Many2one('equipment.loan', required=True, readonly=True)
    date_returned = fields.Date(string='Return Date', required=True, default=fields.Date.context_today)
    condition = fields.Selection([
        ('good', 'Good'),
        ('fair', 'Fair'),
        ('damaged', 'Damaged'),
    ], required=True)
    notes = fields.Text()

    def action_return(self):
        self.ensure_one()
        loan = self.loan_id
        loan._check_manager()
        if loan.state != 'confirmed':
            raise UserError(_("Only confirmed loans can be returned."))
        loan.write({'state': 'returned', 'date_returned': self.date_returned})

        # condition = dict(self._fields['condition'].selection)[self.condition]
        # body = Markup("<p>%s <b>%s</b></p>") % (_("Equipment returned in condition:"), condition)
        # if self.notes:
        #     body += plaintext2html(self.notes)
        # loan.message_post(body=body)
        # return {'type': 'ir.actions.act_window_close'}
