"""Stock requests: sellers ask for stock instead of changing quantities themselves."""
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tools import get_param, send_mail

STATES = [('draft', 'Draft'), ('requested', 'Requested'), ('approved', 'Approved'), ('rejected', 'Rejected')]


class AxmStockRequest(models.Model):
    _name = 'axm.stock.request'
    _description = 'Marketplace Stock Request'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Reference', required=True, copy=False, readonly=True, default='/')
    seller_id = fields.Many2one('res.partner', 'Seller', required=True, index=True,
                                domain=[('axm_seller_state', '=', 'approved')],
                                default=lambda self: self._axm_default_seller())
    product_tmpl_id = fields.Many2one('product.template', 'Product', required=True, ondelete='cascade',
                                      domain=[('axm_seller_id', '!=', False)])
    product_id = fields.Many2one('product.product', 'Variant', compute='_compute_product_id', store=True,
                                 readonly=False, domain="[('product_tmpl_id', '=', product_tmpl_id)]")
    quantity = fields.Float('Quantity to Add', required=True, default=1.0)
    note = fields.Text('Note')
    state = fields.Selection(STATES, default='draft', required=True, tracking=True, index=True)
    reject_reason_id = fields.Many2one('axm.reject.reason', 'Rejection Reason', copy=False)
    reject_note = fields.Text('Rejection Note', copy=False)
    location_id = fields.Many2one('stock.location', 'Location', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    def _axm_default_seller(self):
        partner = self.env.user.partner_id.commercial_partner_id
        return partner if partner.axm_seller_state == 'approved' else False

    @api.depends('product_tmpl_id')
    def _compute_product_id(self):
        for request in self:
            if not request.product_id or request.product_id.product_tmpl_id != request.product_tmpl_id:
                request.product_id = request.product_tmpl_id.product_variant_ids[:1]

    @api.constrains('quantity')
    def _check_quantity(self):
        if any(request.quantity <= 0 for request in self):
            raise ValidationError(_('The quantity must be positive.'))

    @api.constrains('product_tmpl_id', 'seller_id')
    def _check_seller(self):
        for request in self:
            if request.product_tmpl_id.axm_seller_id != request.seller_id:
                raise ValidationError(_('The product must belong to the seller of the request.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].sudo().next_by_code('axm.stock.request') or '/'
        return super().create(vals_list)

    def action_axm_request(self):
        for request in self.filtered(lambda r: r.state == 'draft'):
            request.sudo().state = 'requested'
            if get_param(self.env, 'auto_approve_stock'):
                request.sudo()._axm_approve()
        return True

    def _axm_check_officer(self):
        if not self.env.su and not self.env.user.has_group('axs_marketplace.group_officer'):
            raise UserError(_('Only marketplace officers can do this.'))

    def action_axm_approve(self):
        self._axm_check_officer()
        for request in self.filtered(lambda r: r.state in ('draft', 'requested')):
            request._axm_approve()
        return True

    def _axm_location(self):
        warehouse = False
        params = self.env['ir.config_parameter'].sudo()
        getter = params.get_param if hasattr(params, 'get_param') else params.get_str
        warehouse_id = getter('axs_marketplace.warehouse_id')
        if warehouse_id and warehouse_id.isdigit():
            warehouse = self.env['stock.warehouse'].sudo().browse(int(warehouse_id)).exists()
        if not warehouse:
            warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
        if not warehouse:
            raise UserError(_('Create a warehouse first.'))
        return warehouse.lot_stock_id

    def _axm_approve(self):
        """Add the quantity to the stock of the marketplace warehouse with an inventory adjustment."""
        self.ensure_one()
        product = self.product_id
        if not product.product_tmpl_id._axm_is_storable():
            raise UserError(_('%s is not tracked in stock.') % product.display_name)
        location = self._axm_location()
        Quant = self.env['stock.quant'].sudo().with_context(inventory_mode=True)
        quant = Quant.search([('product_id', '=', product.id), ('location_id', '=', location.id)], limit=1)
        current = quant.quantity if quant else 0.0
        if quant:
            quant.inventory_quantity = current + self.quantity
        else:
            quant = Quant.create({'product_id': product.id, 'location_id': location.id,
                                  'inventory_quantity': self.quantity})
        # the officer approved the request; the adjustment itself is applied as the system, as the inventory
        # adjustment of Odoo 16 and 17 is reserved to stock managers
        quant.with_user(SUPERUSER_ID).action_apply_inventory()
        self.sudo().write({'state': 'approved', 'location_id': location.id})
        product.product_tmpl_id.sudo().axm_low_stock_date = False
        send_mail(self.env, 'axs_marketplace.mail_stock_status', self, 'mail_stock')

    def action_axm_reject(self, reason=False, note=False):
        self._axm_check_officer()
        for request in self.filtered(lambda r: r.state in ('draft', 'requested')):
            request.sudo().write({'state': 'rejected', 'reject_reason_id': reason, 'reject_note': note})
            send_mail(self.env, 'axs_marketplace.mail_stock_status', request, 'mail_stock')
        return True

    def action_axm_open_reject(self):
        return self.env['axm.reject.wizard']._axm_open('axm.stock.request', self.ids, 'stock')
