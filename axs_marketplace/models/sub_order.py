"""Seller orders: the part of a customer order sold by one seller."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [('new', 'New'), ('approved', 'Accepted'), ('shipped', 'Shipped'), ('done', 'Delivered'),
          ('cancel', 'Cancelled')]


class AxmSubOrder(models.Model):
    _name = 'axm.sub.order'
    _description = 'Seller Order'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Reference', required=True, copy=False, readonly=True, default='/')
    order_id = fields.Many2one('sale.order', 'Customer Order', required=True, ondelete='cascade', index=True)
    seller_id = fields.Many2one('res.partner', 'Seller', required=True, index=True)
    partner_id = fields.Many2one(related='order_id.partner_id', string='Customer', store=True)
    partner_shipping_id = fields.Many2one(related='order_id.partner_shipping_id', string='Delivery Address')
    company_id = fields.Many2one(related='order_id.company_id', store=True)
    currency_id = fields.Many2one(related='order_id.currency_id', store=True)
    date_order = fields.Datetime(related='order_id.date_order', store=True, string='Order Date')
    line_ids = fields.One2many('sale.order.line', 'axm_sub_order_id', 'Lines')
    state = fields.Selection(STATES, default='new', required=True, tracking=True, index=True)
    amount_untaxed = fields.Monetary('Untaxed Amount', compute='_compute_amounts', store=True)
    amount_total = fields.Monetary('Total', compute='_compute_amounts', store=True)
    commission_rate = fields.Float('Commission (%)', digits=(5, 2), readonly=True)
    commission_amount = fields.Monetary('Commission', compute='_compute_amounts', store=True)
    seller_amount = fields.Monetary('Seller Earnings', compute='_compute_amounts', store=True)
    tracking_ref = fields.Char('Tracking Reference', tracking=True)
    done_date = fields.Datetime('Delivered On', readonly=True, copy=False)

    @api.depends('line_ids.price_subtotal', 'line_ids.price_total', 'commission_rate')
    def _compute_amounts(self):
        for sub in self:
            untaxed = sum(sub.line_ids.mapped('price_subtotal'))
            sub.amount_untaxed = untaxed
            sub.amount_total = sum(sub.line_ids.mapped('price_total'))
            sub.commission_amount = sub.currency_id.round(untaxed * sub.commission_rate / 100.0) \
                if sub.currency_id else round(untaxed * sub.commission_rate / 100.0, 2)
            sub.seller_amount = untaxed - sub.commission_amount

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].sudo().next_by_code('axm.sub.order') or '/'
        return super().create(vals_list)

    # ------------------------------------------------------------------ access

    def _axm_is_officer(self):
        if self.env.context.get('axm_as_seller'):
            return False
        return self.env.su or self.env.user.has_group('axs_marketplace.group_officer')

    def _axm_check_actor(self):
        """The seller of the order or a marketplace officer."""
        if self._axm_is_officer():
            return
        partner = self.env.user.partner_id.commercial_partner_id
        if any(sub.seller_id != partner for sub in self):
            raise UserError(_('Only the seller of this order or a marketplace officer can do this.'))

    def _axm_set_state(self, new_state, allowed):
        self._axm_check_actor()
        for sub in self:
            if sub.state not in allowed:
                raise UserError(_('%(order)s is %(state)s and cannot move to this status.',
                                  order=sub.name, state=dict(STATES)[sub.state]))
        values = {'state': new_state}
        if new_state == 'done':
            values['done_date'] = fields.Datetime.now()
        self.sudo().write(values)
        return True

    def action_axm_accept(self):
        return self._axm_set_state('approved', ['new'])

    def action_axm_ship(self, tracking_ref=None):
        if tracking_ref is not None:
            self._axm_check_actor()
            self.sudo().write({'tracking_ref': (tracking_ref or '').strip()[:100] or False})
        return self._axm_set_state('shipped', ['new', 'approved'])

    def action_axm_done(self):
        return self._axm_set_state('done', ['shipped'])

    def action_axm_cancel(self):
        if not self._axm_is_officer() and any(sub.state not in ('new', 'approved') for sub in self):
            raise UserError(_('Shipped orders can only be cancelled by a marketplace officer.'))
        return self._axm_set_state('cancel', ['new', 'approved', 'shipped'])

    def action_axm_reset(self):
        if not self._axm_is_officer():
            raise UserError(_('Only marketplace officers can reopen an order.'))
        self.sudo().write({'state': 'new', 'done_date': False})
        return True

    def action_axm_print(self):
        return self.env.ref('axs_marketplace.action_report_sub_order').report_action(self)
