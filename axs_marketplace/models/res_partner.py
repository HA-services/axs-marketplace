"""Sellers: partners with a marketplace status, a shop and their figures."""
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tools import get_param, group_count, group_sum, groups_field, send_mail

SELLER_STATES = [('new', 'New'), ('pending', 'Pending Approval'), ('approved', 'Approved'), ('denied', 'Denied')]
SOCIAL_FIELDS = ['axm_facebook', 'axm_instagram', 'axm_linkedin', 'axm_x', 'axm_youtube']


def slugify(text):
    slug = re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-')
    return slug[:60] or 'shop'


class ResPartner(models.Model):
    _inherit = 'res.partner'

    axm_seller_state = fields.Selection(SELLER_STATES, 'Seller Status', copy=False, index=True, tracking=True)
    axm_is_seller = fields.Boolean('Is a Seller', compute='_compute_axm_is_seller', store=True)
    axm_seller_since = fields.Date('Seller Since', copy=False)
    axm_shop_name = fields.Char('Shop Name', copy=False)
    axm_shop_slug = fields.Char('Shop Address', copy=False, index=True,
                                help='Last part of the shop address: /seller/<shop address>.')
    axm_shop_tagline = fields.Char('Shop Tagline')
    axm_shop_description = fields.Text('Shop Description')
    axm_shop_banner = fields.Image('Shop Banner', max_width=1920, max_height=640)
    axm_shop_published = fields.Boolean('Shop Visible', default=True,
                                        help='Show the shop and profile pages of the seller on the website.')
    axm_commission_custom = fields.Boolean('Own Commission',
                                           help='Use a commission for this seller instead of the global one.')
    axm_commission = fields.Float('Seller Commission (%)', digits=(5, 2))
    axm_low_stock_qty = fields.Float('Low Stock Alert Quantity',
                                     help='Alert the seller when the stock of a product reaches this quantity. '
                                          'Zero uses the global setting.')
    axm_deny_reason_id = fields.Many2one('axm.reject.reason', 'Denial Reason', copy=False)
    axm_deny_note = fields.Text('Denial Note', copy=False)
    axm_facebook = fields.Char('Facebook')
    axm_instagram = fields.Char('Instagram')
    axm_linkedin = fields.Char('LinkedIn')
    axm_x = fields.Char('X')
    axm_youtube = fields.Char('YouTube')
    axm_product_count = fields.Integer('Products', compute='_compute_axm_figures')
    axm_order_count = fields.Integer('Seller Orders', compute='_compute_axm_figures')
    axm_sales = fields.Monetary('Sales', compute='_compute_axm_figures')
    axm_earned = fields.Monetary('Earnings', compute='_compute_axm_figures',
                                 help='Seller share of delivered orders.')
    axm_available = fields.Monetary('Available Balance', compute='_compute_axm_figures',
                                    help='Earnings past the waiting period, minus payments requested or paid.')
    axm_waiting = fields.Monetary('Waiting Earnings', compute='_compute_axm_figures',
                                  help='Earnings of delivered orders still in the waiting period.')
    axm_paid = fields.Monetary('Paid', compute='_compute_axm_figures')
    axm_rating = fields.Float('Rating', compute='_compute_axm_rating', digits=(2, 1))
    axm_review_count = fields.Integer('Reviews', compute='_compute_axm_rating')

    _sql_constraints = [
        ('axm_shop_slug_unique', 'unique(axm_shop_slug)', 'This shop address is already used by another seller.'),
    ]

    @api.depends('axm_seller_state')
    def _compute_axm_is_seller(self):
        for partner in self:
            partner.axm_is_seller = bool(partner.axm_seller_state)

    def _axm_commission_rate(self):
        self.ensure_one()
        return self.axm_commission if self.axm_commission_custom else get_param(self.env, 'commission')

    def _axm_low_stock_qty(self):
        self.ensure_one()
        return self.axm_low_stock_qty or get_param(self.env, 'low_stock_qty')

    def _axm_balances(self):
        """Sales, earnings, waiting, paid and available amounts of the sellers, by seller id."""
        SubOrder = self.env['axm.sub.order'].sudo()
        Payment = self.env['axm.payment'].sudo()
        hold = get_param(self.env, 'payment_hold_days')
        limit = fields.Datetime.now() - timedelta(days=hold)
        ids = self.ids
        sales = group_sum(SubOrder, [('seller_id', 'in', ids), ('state', '!=', 'cancel')], 'seller_id', 'amount_untaxed')
        earned = group_sum(SubOrder, [('seller_id', 'in', ids), ('state', '=', 'done')], 'seller_id', 'seller_amount')
        ripe = group_sum(SubOrder, [('seller_id', 'in', ids), ('state', '=', 'done'), ('done_date', '<=', limit)],
                         'seller_id', 'seller_amount')
        paid = group_sum(Payment, [('seller_id', 'in', ids), ('state', '=', 'paid')], 'seller_id', 'amount')
        engaged = group_sum(Payment, [('seller_id', 'in', ids), ('state', 'in', ['requested', 'progress', 'approved'])],
                            'seller_id', 'amount')
        counts = group_count(SubOrder, [('seller_id', 'in', ids), ('state', '!=', 'cancel')], 'seller_id')
        result = {}
        for seller_id in ids:
            result[seller_id] = {
                'sales': sales.get(seller_id, 0.0),
                'earned': earned.get(seller_id, 0.0),
                'waiting': earned.get(seller_id, 0.0) - ripe.get(seller_id, 0.0),
                'paid': paid.get(seller_id, 0.0),
                'engaged': engaged.get(seller_id, 0.0),
                'available': round(ripe.get(seller_id, 0.0) - paid.get(seller_id, 0.0) - engaged.get(seller_id, 0.0), 2),
                'orders': counts.get(seller_id, 0),
            }
        return result

    def _compute_axm_figures(self):
        sellers = self.filtered('axm_seller_state')
        balances = sellers._axm_balances() if sellers else {}
        products = group_count(self.env['product.template'].sudo().with_context(active_test=False),
                               [('axm_seller_id', 'in', sellers.ids)], 'axm_seller_id') if sellers else {}
        for partner in self:
            values = balances.get(partner.id, {})
            partner.axm_product_count = products.get(partner.id, 0)
            partner.axm_order_count = values.get('orders', 0)
            partner.axm_sales = values.get('sales', 0.0)
            partner.axm_earned = values.get('earned', 0.0)
            partner.axm_waiting = values.get('waiting', 0.0)
            partner.axm_paid = values.get('paid', 0.0)
            partner.axm_available = values.get('available', 0.0)

    def _compute_axm_rating(self):
        Review = self.env['axm.seller.review'].sudo()
        sellers = self.filtered('axm_seller_state')
        domain = [('seller_id', 'in', sellers.ids), ('state', '=', 'published')]
        totals = group_sum(Review, domain, 'seller_id', 'rating') if sellers else {}
        counts = group_count(Review, domain, 'seller_id') if sellers else {}
        for partner in self:
            count = counts.get(partner.id, 0)
            partner.axm_review_count = count
            partner.axm_rating = round(totals.get(partner.id, 0) / count, 1) if count else 0.0

    @api.constrains('axm_commission')
    def _check_axm_commission(self):
        for partner in self:
            if not 0 <= partner.axm_commission <= 100:
                raise ValidationError(_('The commission must be between 0 and 100%.'))

    @api.constrains('axm_shop_slug')
    def _check_axm_shop_slug(self):
        for partner in self.filtered('axm_shop_slug'):
            if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', partner.axm_shop_slug):
                raise ValidationError(_('The shop address may only contain lowercase letters, digits and dashes.'))

    def _axm_unique_slug(self, base):
        slug = slugify(base)
        candidate, index = slug, 1
        Partner = self.sudo().with_context(active_test=False)
        while Partner.search_count([('axm_shop_slug', '=', candidate), ('id', 'not in', self.ids)]):
            index += 1
            candidate = '%s-%s' % (slug, index)
        return candidate

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        for partner in partners.filtered(lambda p: p.axm_seller_state and not p.axm_shop_slug):
            partner.axm_shop_slug = partner._axm_unique_slug(partner.axm_shop_name or partner.name)
        return partners

    def write(self, vals):
        if 'axm_shop_slug' in vals and vals['axm_shop_slug']:
            vals['axm_shop_slug'] = slugify(vals['axm_shop_slug'])
            taken = self.sudo().with_context(active_test=False).search_count(
                [('axm_shop_slug', '=', vals['axm_shop_slug']), ('id', 'not in', self.ids)])
            if taken or len(self) > 1:
                raise ValidationError(_('The shop address "%s" is already used by another seller.', vals['axm_shop_slug']))
        result = super().write(vals)
        if vals.get('axm_seller_state'):
            for partner in self.filtered(lambda p: not p.axm_shop_slug):
                partner.axm_shop_slug = partner._axm_unique_slug(partner.axm_shop_name or partner.name)
        return result

    # ------------------------------------------------------------------ workflow

    def _axm_check_officer(self):
        if not self.env.user.has_group('axs_marketplace.group_officer'):
            raise UserError(_('Only marketplace officers can do this.'))

    def action_axm_submit(self):
        for partner in self:
            if partner.axm_seller_state not in ('new', 'denied'):
                continue
            partner.axm_seller_state = 'pending'
            send_mail(self.env, 'axs_marketplace.mail_seller_request', partner, 'mail_seller')
            if get_param(self.env, 'auto_approve_seller'):
                partner.sudo()._axm_approve()
        return True

    def action_axm_approve(self):
        self._axm_check_officer()
        for partner in self.filtered(lambda p: p.axm_seller_state in ('new', 'pending', 'denied')):
            partner._axm_approve()
        return True

    def _axm_approve(self):
        self.ensure_one()
        self.sudo().write({'axm_seller_state': 'approved', 'axm_deny_reason_id': False, 'axm_deny_note': False,
                           'axm_seller_since': self.axm_seller_since or fields.Date.today()})
        self._axm_set_user_access()
        send_mail(self.env, 'axs_marketplace.mail_seller_status', self, 'mail_seller')

    def _axm_set_user_access(self):
        """Approved sellers of the internal type become internal users with the Seller group."""
        self.ensure_one()
        if get_param(self.env, 'seller_user_type') != 'internal':
            return
        field = groups_field(self.env)
        seller_group = self.env.ref('axs_marketplace.group_seller')
        for user in self.sudo().user_ids:
            if seller_group in user[field]:
                continue
            portal = self.env.ref('base.group_portal')
            user.write({field: [(3, portal.id), (4, self.env.ref('base.group_user').id), (4, seller_group.id)]})

    def action_axm_deny(self, reason=False, note=False):
        self._axm_check_officer()
        for partner in self.filtered(lambda p: p.axm_seller_state in ('new', 'pending', 'approved')):
            partner.sudo().write({'axm_seller_state': 'denied', 'axm_deny_reason_id': reason, 'axm_deny_note': note})
            send_mail(self.env, 'axs_marketplace.mail_seller_status', partner, 'mail_seller')
        return True

    def action_axm_open_deny(self):
        return self.env['axm.reject.wizard']._axm_open('res.partner', self.ids, 'seller')

    def action_axm_open_products(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Products'), 'res_model': 'product.template',
                'view_mode': 'list,form', 'domain': [('axm_seller_id', '=', self.id)],
                'context': {'default_axm_seller_id': self.id}}

    def action_axm_open_orders(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Seller Orders'), 'res_model': 'axm.sub.order',
                'view_mode': 'list,form', 'domain': [('seller_id', '=', self.id)]}

    def action_axm_open_payments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Seller Payments'), 'res_model': 'axm.payment',
                'view_mode': 'list,form', 'domain': [('seller_id', '=', self.id)],
                'context': {'default_seller_id': self.id}}

    def action_axm_open_reviews(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Reviews'), 'res_model': 'axm.seller.review',
                'view_mode': 'list,form', 'domain': [('seller_id', '=', self.id)]}

    def _axm_social_links(self):
        self.ensure_one()
        names = {'axm_facebook': 'Facebook', 'axm_instagram': 'Instagram', 'axm_linkedin': 'LinkedIn',
                 'axm_x': 'X', 'axm_youtube': 'YouTube'}
        links = [(names[name], self[name]) for name in SOCIAL_FIELDS if self[name]]
        if self.website:
            links.insert(0, (_('Website'), self.website))
        return [(label, url if url.startswith(('http://', 'https://')) else 'https://' + url) for label, url in links]
