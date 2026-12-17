from odoo import api, fields, models

from .tools import DEFAULTS, PARAM_PREFIX, get_param, set_param

# settings field -> marketplace setting key. The values are read and written here rather than with config_parameter,
# so that a setting that is on by default can be turned off and a number can be set to zero.
FIELDS = {
    'axm_seller_user_type': 'seller_user_type',
    'axm_auto_approve_seller': 'auto_approve_seller',
    'axm_auto_approve_product': 'auto_approve_product',
    'axm_auto_approve_stock': 'auto_approve_stock',
    'axm_commission': 'commission',
    'axm_payment_min': 'payment_min',
    'axm_payment_hold_days': 'payment_hold_days',
    'axm_auto_payout': 'auto_payout',
    'axm_low_stock_qty': 'low_stock_qty',
    'axm_review_auto_publish': 'review_auto_publish',
    'axm_mail_seller': 'mail_seller',
    'axm_mail_product': 'mail_product',
    'axm_mail_order': 'mail_order',
    'axm_mail_stock': 'mail_stock',
    'axm_mail_payment': 'mail_payment',
}


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    axm_seller_user_type = fields.Selection([('portal', 'Portal users (website dashboard)'),
                                             ('internal', 'Internal users (backend)')], 'Seller Accounts')
    axm_auto_approve_seller = fields.Boolean('Approve Sellers Automatically')
    axm_auto_approve_product = fields.Boolean('Approve Products Automatically')
    axm_auto_approve_stock = fields.Boolean('Approve Stock Requests Automatically')
    axm_commission = fields.Float('Commission (%)')
    axm_payment_min = fields.Float('Minimum Payment Request')
    axm_payment_hold_days = fields.Integer('Waiting Period (days)')
    axm_auto_payout = fields.Boolean('Monthly Payment Requests')
    axm_low_stock_qty = fields.Float('Low Stock Alert Quantity')
    axm_review_auto_publish = fields.Boolean('Publish Reviews Automatically')
    axm_mail_seller = fields.Boolean('Seller Emails')
    axm_mail_product = fields.Boolean('Product Emails')
    axm_mail_order = fields.Boolean('Order Emails')
    axm_mail_stock = fields.Boolean('Stock Emails')
    axm_mail_payment = fields.Boolean('Payment Emails')
    axm_warehouse_id = fields.Many2one('stock.warehouse', 'Marketplace Warehouse',
                                       help='Warehouse that receives the stock of approved stock requests.')

    @api.model
    def get_values(self):
        values = super().get_values()
        for name, key in FIELDS.items():
            values[name] = get_param(self.env, key)
        params = self.env['ir.config_parameter'].sudo()
        getter = params.get_param if hasattr(params, 'get_param') else params.get_str
        warehouse = getter(PARAM_PREFIX + 'warehouse_id')
        values['axm_warehouse_id'] = int(warehouse) if warehouse and str(warehouse).isdigit() and \
            self.env['stock.warehouse'].sudo().browse(int(warehouse)).exists() else False
        return values

    def set_values(self):
        super().set_values()
        for name, key in FIELDS.items():
            value = self[name]
            default = DEFAULTS[key]
            if isinstance(default, bool):
                value = 'True' if value else 'False'
            elif isinstance(default, (int, float)):
                value = repr(max(value or 0, 0))
            else:
                value = value or default
            set_param(self.env, key, value)
        set_param(self.env, 'warehouse_id', str(self.axm_warehouse_id.id) if self.axm_warehouse_id else False)
