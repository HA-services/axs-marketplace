"""Seller products and their approval."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .tools import get_param, send_mail

PRODUCT_STATES = [('draft', 'Draft'), ('pending', 'Pending Approval'), ('approved', 'Approved'),
                  ('rejected', 'Rejected')]


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    axm_seller_id = fields.Many2one('res.partner', 'Seller', index=True, tracking=True,
                                    domain=[('axm_seller_state', '=', 'approved')])
    axm_state = fields.Selection(PRODUCT_STATES, 'Marketplace Status', default='draft', copy=False, tracking=True)
    axm_reject_reason_id = fields.Many2one('axm.reject.reason', 'Rejection Reason', copy=False)
    axm_reject_note = fields.Text('Rejection Note', copy=False)
    axm_low_stock_date = fields.Date('Low Stock Alert Sent', copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        user_partner = self.env.user.partner_id
        if self.env.user.has_group('axs_marketplace.group_seller') \
                and not self.env.user.has_group('axs_marketplace.group_officer'):
            for vals in vals_list:
                vals['axm_seller_id'] = user_partner.id
                vals['axm_state'] = 'draft'
                vals.pop('is_published', None)
                vals.pop('website_published', None)
        return super().create(vals_list)

    def write(self, vals):
        published = vals.get('is_published') or vals.get('website_published')
        if published:
            blocked = self.filtered(lambda p: p.axm_seller_id and p.axm_state != 'approved')
            if blocked:
                raise UserError(_('Approve marketplace products before publishing them: %s')
                                % ', '.join(blocked.mapped('name')))
        if not self.env.su and not self.env.user.has_group('axs_marketplace.group_officer') \
                and ('axm_state' in vals or 'axm_seller_id' in vals) \
                and self.env.user.has_group('axs_marketplace.group_seller'):
            raise UserError(_('Only marketplace officers can change the seller or the status of a product.'))
        return super().write(vals)

    def action_axm_submit(self):
        for product in self.filtered(lambda p: p.axm_seller_id and p.axm_state in ('draft', 'rejected')):
            product.sudo().write({'axm_state': 'pending'})
            if get_param(self.env, 'auto_approve_product'):
                product.sudo()._axm_approve()
        return True

    def _axm_check_officer(self):
        if not self.env.user.has_group('axs_marketplace.group_officer'):
            raise UserError(_('Only marketplace officers can do this.'))

    def action_axm_approve(self):
        self._axm_check_officer()
        for product in self.filtered(lambda p: p.axm_seller_id and p.axm_state != 'approved'):
            product._axm_approve()
        return True

    def _axm_approve(self):
        self.ensure_one()
        self.sudo().write({'axm_state': 'approved', 'axm_reject_reason_id': False, 'axm_reject_note': False,
                           'sale_ok': True})
        self.sudo().write({'is_published': True})
        send_mail(self.env, 'axs_marketplace.mail_product_status', self, 'mail_product')

    def action_axm_reject(self, reason=False, note=False):
        self._axm_check_officer()
        for product in self.filtered('axm_seller_id'):
            product.sudo().write({'axm_state': 'rejected', 'is_published': False, 'axm_reject_reason_id': reason,
                                  'axm_reject_note': note})
            send_mail(self.env, 'axs_marketplace.mail_product_status', product, 'mail_product')
        return True

    def action_axm_open_reject(self):
        return self.env['axm.reject.wizard']._axm_open('product.template', self.ids, 'product')

    def action_axm_reset(self):
        for product in self.filtered(lambda p: p.axm_seller_id and p.axm_state == 'rejected'):
            product.sudo().write({'axm_state': 'draft'})
        return True

    @api.model
    def _axm_cron_low_stock(self):
        """Email sellers once a day about products at or under their alert quantity."""
        today = fields.Date.today()
        products = self.sudo().search([('axm_seller_id', '!=', False), ('axm_state', '=', 'approved'),
                                       '|', ('axm_low_stock_date', '=', False), ('axm_low_stock_date', '<', today)])
        alerted = self.browse()
        for product in products:
            if not product._axm_is_storable():
                continue
            if product.qty_available <= product.axm_seller_id._axm_low_stock_qty():
                alerted |= product
        for product in alerted:
            send_mail(self.env, 'axs_marketplace.mail_low_stock', product, 'mail_stock')
        alerted.write({'axm_low_stock_date': today})
        return alerted

    def _axm_is_storable(self):
        self.ensure_one()
        if 'is_storable' in self._fields:
            return self.is_storable
        return self.type == 'product'
