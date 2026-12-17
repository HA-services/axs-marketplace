from odoo import fields, models


class AxmRejectReason(models.Model):
    _name = 'axm.reject.reason'
    _description = 'Marketplace Rejection Reason'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    applies_to = fields.Selection([('seller', 'Sellers'), ('product', 'Products'), ('stock', 'Stock requests'),
                                   ('all', 'Everything')], default='all', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
