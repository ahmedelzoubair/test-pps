from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestEquipmentLoan(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.today()
        it, sales = cls.env['hr.department'].create([{'name': 'IT'}, {'name': 'Sales'}])

        cls.manager_user = new_test_user(
            cls.env, 'loan_manager', groups='equipment_loan_management.group_equipment_manager')
        cls.other_manager_user = new_test_user(
            cls.env, 'loan_other_manager', groups='equipment_loan_management.group_equipment_manager')
        cls.user = new_test_user(
            cls.env, 'loan_user', groups='equipment_loan_management.group_equipment_user')
        cls.sales_user = new_test_user(
            cls.env, 'loan_sales_user', groups='equipment_loan_management.group_equipment_user')

        Employee = cls.env['hr.employee']
        cls.manager = Employee.create({
            'name': 'IT Manager', 'user_id': cls.manager_user.id, 'department_id': it.id,
        })
        cls.employee = Employee.create({
            'name': 'Alice', 'user_id': cls.user.id, 'department_id': it.id, 'parent_id': cls.manager.id,
        })
        cls.other_manager = Employee.create({
            'name': 'Sales Manager', 'user_id': cls.other_manager_user.id, 'department_id': sales.id,
        })
        cls.sales_employee = Employee.create({
            'name': 'Bob', 'user_id': cls.sales_user.id, 'department_id': sales.id,
            'parent_id': cls.other_manager.id,
        })

        category = cls.env['equipment.category'].create({'name': 'Laptops'})
        cls.item = cls.env['equipment.item'].create({
            'name': 'ThinkPad T14', 'serial_number': 'TP-0001', 'category_id': category.id,
        })

    def _create_loan(self, employee=None, **values):
        return self.env['equipment.loan'].create({
            'employee_id': (employee or self.employee).id,
            'item_id': self.item.id,
            'date_out': self.today,
            'date_due': self.today + timedelta(days=7),
            **values,
        })

    def _return(self, loan, **values):
        wizard = self.env['equipment.loan.return.wizard'].with_user(self.manager_user).with_context(
            default_loan_id=loan.id,
        ).create({'condition': 'good', **values})
        wizard.action_return()

    def test_item_cannot_be_on_two_confirmed_loans(self):
        first = self._create_loan()
        second = self._create_loan(self.sales_employee)
        first.action_confirm()
        with self.assertRaises(ValidationError):
            second.action_confirm()

    def test_dates_are_checked(self):
        with self.assertRaises(ValidationError):
            self._create_loan(date_due=self.today - timedelta(days=1))

        loan = self._create_loan()
        loan.action_confirm()
        with self.assertRaises(ValidationError):
            self._return(loan, date_returned=self.today - timedelta(days=1))

    def test_workflow(self):
        loan = self._create_loan().with_user(self.manager_user)
        self.assertEqual(loan.state, 'draft')
        self.assertTrue(loan.name.startswith('LOAN/'))

        loan.action_confirm()
        self.assertEqual(loan.state, 'confirmed')
        self.assertEqual(self.item.state, 'on_loan')
        self.assertEqual(self.item.current_employee_id, self.employee)

        self._return(loan)
        self.assertEqual(loan.state, 'returned')
        self.assertEqual(self.item.state, 'available')
        self.assertFalse(self.item.current_employee_id)

        with self.assertRaises(UserError):
            self._return(loan)
        with self.assertRaises(UserError):
            loan.action_open_return_wizard()
        with self.assertRaises(UserError):
            loan.action_cancel()
        with self.assertRaises(UserError):
            loan.action_confirm()
        with self.assertRaises(UserError):
            loan.unlink()

    def test_cancel(self):
        loan = self._create_loan().with_user(self.manager_user)
        loan.action_confirm()
        loan.action_cancel()
        self.assertEqual(loan.state, 'cancelled')
        self.assertEqual(self.item.state, 'available')
        with self.assertRaises(UserError):
            loan.action_cancel()

    def test_return_wizard(self):
        loan = self._create_loan()
        loan.action_confirm()
        action = loan.with_user(self.manager_user).action_open_return_wizard()
        wizard = self.env[action['res_model']].with_user(self.manager_user).with_context(action['context']).create({
            'date_returned': self.today + timedelta(days=2),
            'condition': 'damaged',
            'notes': 'Cracked screen',
        })
        self.assertEqual(wizard.loan_id, loan)

        wizard.action_return()
        self.assertEqual(loan.state, 'returned')
        self.assertEqual(loan.date_returned, self.today + timedelta(days=2))
        message = loan.message_ids.filtered(lambda m: 'Cracked screen' in m.body)
        self.assertEqual(len(message), 1)
        self.assertIn('Damaged', message.body)

    def test_user_cannot_read_other_users_loan(self):
        loan = self._create_loan(self.sales_employee)
        self.assertNotIn(loan, self.env['equipment.loan'].with_user(self.user).search([]))
        with self.assertRaises(AccessError):
            loan.with_user(self.user).read(['name'])

    def test_user_cannot_change_state(self):
        loan = self.env['equipment.loan'].with_user(self.user).create({
            'item_id': self.item.id,
            'date_due': self.today + timedelta(days=3),
        })
        self.assertEqual(loan.employee_id, self.employee)
        with self.assertRaises(AccessError):
            loan.action_confirm()
        with self.assertRaises(AccessError):
            loan.write({'state': 'confirmed'})

        loan.with_user(self.manager_user).action_confirm()
        with self.assertRaises(UserError):
            loan.write({'notes': 'Changed after confirmation'})

    def test_manager_only_sees_direct_reports(self):
        report_loan = self._create_loan()
        other_loan = self._create_loan(self.sales_employee)
        visible = self.env['equipment.loan'].with_user(self.manager_user).search([])
        self.assertIn(report_loan, visible)
        self.assertNotIn(other_loan, visible)
        with self.assertRaises(AccessError):
            other_loan.with_user(self.manager_user).action_confirm()

        admin = self.env.ref('base.user_admin')
        self.assertIn(other_loan, self.env['equipment.loan'].with_user(admin).search([]))

        # changing Bob's Manager must switch the visible loans right away
        self.sales_employee.parent_id = self.manager
        self.assertIn(other_loan, self.env['equipment.loan'].with_user(self.manager_user).search([]))
        self.assertNotIn(other_loan, self.env['equipment.loan'].with_user(self.other_manager_user).search([]))

    def test_manager_does_not_see_other_managers_report(self):
        report_loan = self._create_loan()
        other_loan = self._create_loan(self.sales_employee)
        Loan = self.env['equipment.loan']
        self.assertIn(report_loan, Loan.with_user(self.manager_user).search([]))
        self.assertNotIn(other_loan, Loan.with_user(self.manager_user).search([]))
        with self.assertRaises(AccessError):
            other_loan.with_user(self.manager_user).read(['name'])
        self.assertIn(other_loan, Loan.with_user(self.other_manager_user).search([]))
        self.assertNotIn(report_loan, Loan.with_user(self.other_manager_user).search([]))

    def test_overdue_notification(self):
        Loan = self.env['equipment.loan']
        loan = self._create_loan(
            date_out=self.today - timedelta(days=10),
            date_due=self.today - timedelta(days=4),
        )
        loan.action_confirm()
        self.assertTrue(loan.is_overdue)
        self.assertEqual(loan.days_overdue, (fields.Date.context_today(loan) - loan.date_due).days)
        self.assertIn(loan, Loan.search([('is_overdue', '=', True)]))

        Loan._cron_notify_overdue()
        self.assertTrue(loan.overdue_notified)
        self.assertEqual(loan.activity_ids.user_id, self.user | self.manager_user)

        Loan._cron_notify_overdue()
        self.assertEqual(len(loan.activity_ids), 2, "the same overdue loan must not be notified twice")

        loan.date_due = self.today - timedelta(days=1)
        self.assertFalse(loan.overdue_notified)

        # the delay stays visible after the return, counted up to the return date
        self._return(loan)
        self.assertFalse(loan.is_overdue)
        self.assertEqual(loan.days_overdue, (loan.date_returned - loan.date_due).days)
        self.assertNotIn(loan, Loan.search([('is_overdue', '=', True)]))

    def test_due_date_locked_after_confirm(self):
        loan = self._create_loan().with_user(self.manager_user)
        loan.date_due = self.today + timedelta(days=10)
        loan.action_confirm()
        with self.assertRaises(UserError):
            loan.date_due = self.today + timedelta(days=20)
        self.assertEqual(loan.date_due, self.today + timedelta(days=10))

    def test_loan_receipt(self):
        loan = self._create_loan()
        html = self.env['ir.actions.report'].with_user(self.user)._render_qweb_html(
            'equipment_loan_management.action_report_equipment_loan', loan.ids)[0]
        self.assertIn(b'TP-0001', html)
