from odoo import _, fields, models

from .tools import send_mail


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    axm_sub_order_ids = fields.One2many('axm.sub.order', 'order_id', 'Seller Orders')
    axm_sub_order_count = fields.Integer('Seller Order Count', compute='_compute_axm_sub_order_count')

    def _compute_axm_sub_order_count(self):
        for order in self:
            order.axm_sub_order_count = len(order.axm_sub_order_ids)

    def action_confirm(self):
        result = super().action_confirm()
        self._axm_create_sub_orders()
        return result

    def _axm_create_sub_orders(self):
        """One seller order per seller of the confirmed orders, created once."""
        SubOrder = self.env['axm.sub.order'].sudo()
        created = SubOrder
        for order in self:
            lines = order.order_line.filtered(
                lambda l: l.product_id.product_tmpl_id.axm_seller_id and not l.axm_sub_order_id and not l.display_type)
            sellers = lines.mapped('product_id.product_tmpl_id.axm_seller_id')
            for seller in sellers:
                seller_lines = lines.filtered(lambda l: l.product_id.product_tmpl_id.axm_seller_id == seller)
                sub = SubOrder.create({'order_id': order.id, 'seller_id': seller.id,
                                       'commission_rate': seller._axm_commission_rate()})
                seller_lines.sudo().write({'axm_sub_order_id': sub.id})
                created |= sub
        for sub in created:
            send_mail(self.env, 'axs_marketplace.mail_new_order', sub, 'mail_order')
        return created

    def _action_cancel(self):
        result = super()._action_cancel()
        self.mapped('axm_sub_order_ids').filtered(lambda s: s.state != 'done').sudo().write({'state': 'cancel'})
        return result

    def action_axm_open_sub_orders(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Seller Orders'), 'res_model': 'axm.sub.order',
                'view_mode': 'list,form', 'domain': [('order_id', '=', self.id)]}


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    axm_sub_order_id = fields.Many2one('axm.sub.order', 'Seller Order', copy=False, index=True)
    axm_seller_id = fields.Many2one(related='product_id.product_tmpl_id.axm_seller_id', string='Seller')
