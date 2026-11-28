# Equipment Loan Management

Odoo 18.0 Community module to lend company equipment (laptops, monitors, phones...) to
employees and follow up on returns: who has what, when it is due back, and what is overdue.

Depends only on `base`, `mail` and `hr`.

## Installation

1. Put the `equipment_loan_management` folder in a directory listed in `addons_path`.
2. Restart Odoo, activate the developer mode and click **Apps > Update Apps List**.
3. Search for **Equipment Loan Management** and activate it, or from the command line:

   ```bash
   ./odoo-bin -c <conf> -d <db> -i equipment_loan_management
   ```

4. In **Settings > Users**, give people the *Equipment User* or *Equipment Manager* access
   (section *Equipment Loan*). The administrator is added to *Equipment Manager* on install.
5. Link every employee to their user (**Employee > Settings > Related User**) and set their
   Manager (**Employee > Work Information > Manager**): loans are matched to users through the
   employee, and managers through the employee's Manager field (`parent_id`).

## Demo data and translations

- `demo/equipment_loan_demo.xml` (loaded only when the database has demo data): 4 categories,
  8 items and 7 loans on the `hr` demo employees, one per situation: confirmed, overdue, returned
  late, returned on time, two drafts and a cancelled one. Dates are relative to the install date.
  Marc Demo (`demo` / `demo`) is added to *Equipment User*; his Manager is Mitchell Admin.
- `i18n/equipment_loan_management.pot` is the translation template, `i18n/ar.po` the Arabic
  translation. Activate Arabic in **Settings > Languages** (or `--load-language=ar_001`); after
  changing a term, regenerate the template with
  `./odoo-bin -c <conf> -d <db> --i18n-export=equipment_loan_management.pot --modules=equipment_loan_management`.

## Running the tests

```bash
./odoo-bin -c <conf> -d <new_db> -i equipment_loan_management --test-tags /equipment_loan_management --stop-after-init
```

`tests/test_equipment_loan.py` (`TransactionCase`, tagged `post_install`, `-at_install`) checks:

- constraints: an item cannot be on two confirmed loans, due date after loan date, return date not before loan date;
- workflow: Draft -> Confirmed -> Returned, and that returning twice, cancelling a returned or
  cancelled loan, confirming a non-draft loan and deleting a non-draft loan all raise;
- the return wizard: return date, state, and condition + notes posted in the chatter;
- access: an Equipment User cannot read another user's loan, cannot confirm or change the state,
  cannot edit a confirmed loan; a manager sees a direct report's loan but not the loan of an
  employee whose Manager is someone else (also right after the Manager field changes); the
  administrator sees everything;
- overdue: `is_overdue` / `days_overdue`, the search on `is_overdue`, the cron (activities for the
  employee and their Manager if that Manager is an Equipment Manager, only once, reset when the
  due date changes);
- the Loan Receipt renders for an Equipment User.

## How it works

**Workflow.** Draft -> Confirmed (the item is out) -> Returned. A loan can be cancelled from Draft
or Confirmed. Employees create their own loans in Draft and can edit or delete them while they are
in Draft. Equipment Managers confirm, return (wizard: return date, condition, notes) and cancel.

The transitions are model methods (`action_confirm`, `action_cancel`, `action_open_return_wizard`,
and the wizard's `action_return`) that check the user's group and the current state in Python, so
hiding the buttons is not the only protection. `create()` and `write()` also refuse a state change
from a non-manager, so a direct RPC `write({'state': 'confirmed'})` is blocked as well.

**Visibility (record rules on `equipment.loan`).**

| Rule | Group | Domain |
|---|---|---|
| Own loans | Equipment User | `[('employee_id.user_id', '=', user.id)]` |
| Direct reports | Equipment Manager | `[('employee_id.parent_id.user_id', '=', user.id)]` |
| Administrators | Settings / Administration | `[(1, '=', 1)]` |
| Multi-company (global) | - | `[('company_id', 'in', company_ids)]` |

A manager sees the loans of employees whose Manager field (`parent_id`) is them. Employees with no
Manager are visible only to administrators. Group rules are combined with OR, then AND with the
global rule. Items and categories have no
company and are shared.

**Overdue alerts.** A daily cron (`Equipment Loan: notify overdue loans`) looks for confirmed loans
past their due date with `overdue_notified = False`, processes them 200 at a time, schedules a
To-Do activity for the employee's user and their Manager's user (`parent_id.user_id`), if that
Manager is an Equipment Manager (otherwise they would get an activity on a loan they cannot open), sets
`overdue_notified`, and reports progress with `ir.cron._notify_progress()`. When there is work
left, Odoo calls the method again right away. The due date cannot be changed after confirmation.

**Late returns.** After a late return the *Overdue* ribbon, the red row in the list and *Days
Overdue* stay visible; *Days Overdue* is then frozen at return date minus due date. `is_overdue`
(the *Overdue* filter and the cron) still only means "confirmed and past due".

**Report.** *Print > Loan Receipt* on a loan: employee (name, department, job), item (name,
serial number, category), dates, notes, and signature lines for the employee and the manager.

## Assumptions

- Four states, as the written brief sets them (the call mentioned more).
- Employees create loans; managers confirm, return and cancel.
- Cancel only from Draft or Confirmed.
- The overdue alert is an activity (no mail server needed) for the employee and their Manager, if
  that Manager is an Equipment Manager, sent once per loan and again only if the due date changes.
- "Open loans" on the employee means Draft + Confirmed.
- Return condition: good / fair / damaged.
- Date fields, not Datetime.
- Extra item fields: part number, description, current holder.

## Stored and non-stored computed fields

`days_overdue` and `is_overdue` depend on today's date. A stored field is only recomputed when one
of its dependencies changes, and "today" is not a field, so a stored value would go stale the next
day (a loan due yesterday would still say "not overdue") unless a cron rewrote every open loan every
night. Computing them when they are read is always correct and costs a date comparison. A non-stored
field cannot be searched in SQL, so `is_overdue` has a search method that turns the filter into
`state = 'confirmed' AND date_due < today`; the *Overdue* filter and the cron rely on it.

The item's `state` and `current_employee_id` only change when one of its loans changes, and the ORM
recomputes them through `@api.depends('loan_ids.state', 'loan_ids.employee_id')`, so a stored value
is never stale. They have to be stored because they are used in domains and filters (the loan only
offers available items), grouped by, shown in the kanban, and tracked in the item's chatter. As a
bonus, confirming a loan always writes the item row, so two managers confirming the same item at the
same moment collide on that row in PostgreSQL; the second transaction is retried and then stopped
by the constraint.

## Differences from the brief

- **Manager record rule.** The brief gives `[(1, '=', 1)]`, which would show every loan to every
  manager. The manager rule instead only matches loans of employees whose Manager field
  (`parent_id`) is them (plus their own loans through the User rule). The domain only uses
  `user.id`, so the reports are resolved by SQL at query time; a domain built from
  `user.employee_ids.child_ids.ids` would be frozen in Odoo's per-user rule cache and a change of
  Manager would not show up until the cache is cleared.
- **Administrators.** An extra rule gives users of *Settings / Administration* all loans. They can
  edit any access rule anyway, and someone must be able to handle loans of employees without a
  Manager. As `base.user_admin` is also an Equipment Manager, the admin sees every loan; managers
  should be normal users.
- **Test command.** The brief writes `equipment_loan`; the technical name is
  `equipment_loan_management`, so that is what `-i` and `--test-tags` use.
- **Kanban.** `t-name="kanban-box"` is used as requested. Odoo 18 deprecates it in favour of
  `t-name="card"` and logs a warning at install; it still works.
- **Form for managers.** `notes` appears twice in the loan form, one node per group
  (`groups` / `groups="!..."`, like `pricelist_id` in the core sale form), so managers can edit the
  notes of a confirmed loan while employees only edit drafts. The due date is locked for everyone
  once the loan is confirmed (`write()` refuses it too). Odoo 18 refuses `groups_id` on an
  inherited view, which would have been the other way to do it.

## Known limitations

- An employee with no Manager is only visible to themselves and to administrators.
- Items are shared, so the item's *Current Holder* is visible to everyone who can see equipment, also
  for employees who are not their reports; the loans themselves (dates, notes, history) are not.
