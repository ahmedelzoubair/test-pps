from odoo import fields, models


class EquipmentCategory(models.Model):
    _name = 'equipment.category'
    _description = 'Equipment Category'
    _order = 'name'

    name = fields.Char(required=True)
    item_ids = fields.One2many('equipment.item', 'category_id', string='Items')
