"""Figures of the marketplace dashboard."""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .tools import group_count, group_sum

PERIODS = {'week': 7, 'month': 30, 'year': 365}


class AxmDashboard(models.AbstractModel):
    _name = 'axm.dashboard'
    _description = 'Marketplace Dashboard'

    @api.model
    def axm_data(self, period='month', seller_id=False):
        """Overview of the marketplace, or of one seller, for a period compared to the period before."""
        user = self.env.user
        officer = user.has_group('axs_marketplace.group_officer')
        if not officer:
            if not user.has_group('axs_marketplace.group_seller'):
                raise AccessError(_('Only marketplace sellers and officers can open the dashboard.'))
            seller_id = user.partner_id.commercial_partner_id.id
        seller_id = int(seller_id) if seller_id else False
        now = fields.Datetime.now()
        days = PERIODS.get(period)
        start = now - timedelta(days=days) if days else False
        previous_start = start - timedelta(days=days) if days else False

        SubOrder = self.env['axm.sub.order'].sudo()
        Product = self.env['product.template'].sudo().with_context(active_test=False)
        base = [('state', '!=', 'cancel')]
        product_base = [('axm_seller_id', '!=', False)]
        if seller_id:
            base.append(('seller_id', '=', seller_id))
            product_base = [('axm_seller_id', '=', seller_id)]

        def window(domain, field, begin, end):
            result = list(domain)
            if begin:
                result.append((field, '>=', begin))
            if end:
                result.append((field, '<', end))
            return result

        def figures(begin, end):
            orders = SubOrder.search_read(window(base, 'date_order', begin, end),
                                          ['amount_untaxed', 'commission_amount', 'seller_amount'])
            return {
                'orders': len(orders),
                'sales': sum(o['amount_untaxed'] for o in orders),
                'commission': sum(o['commission_amount'] for o in orders),
                'earnings': sum(o['seller_amount'] for o in orders),
                'products': Product.search_count(window(product_base, 'create_date', begin, end)),
            }

        current = figures(start, False)
        previous = figures(previous_start, start) if days else None
        cards = []
        labels = [('orders', _('Seller orders')), ('sales', _('Sales')), ('commission', _('Commission')),
                  ('earnings', _('Seller earnings')), ('products', _('New products'))]
        for key, label in labels:
            value, before = current[key], previous[key] if previous else None
            change = None
            if before:
                change = round((value - before) * 100.0 / before, 1)
            elif previous is not None and value:
                change = 100.0
            cards.append({'key': key, 'label': label, 'value': round(value, 2), 'previous': before,
                          'change': change, 'money': key in ('sales', 'commission', 'earnings')})

        Line = self.env['sale.order.line'].sudo()
        line_domain = [('axm_sub_order_id', '!=', False), ('axm_sub_order_id.state', '!=', 'cancel')]
        if seller_id:
            line_domain.append(('axm_sub_order_id.seller_id', '=', seller_id))
        if start:
            line_domain.append(('axm_sub_order_id.date_order', '>=', start))
        amounts = group_sum(Line, line_domain, 'product_id', 'price_subtotal')
        quantities = group_sum(Line, line_domain, 'product_id', 'product_uom_qty')
        top_ids = sorted(amounts, key=lambda k: amounts[k], reverse=True)[:5]
        products = self.env['product.product'].sudo().browse(top_ids)
        top_products = [{'id': p.id, 'name': p.display_name, 'amount': amounts[p.id], 'qty': quantities.get(p.id, 0)}
                        for p in products]

        Partner = self.env['res.partner'].sudo()
        states = group_count(Partner, [('axm_seller_state', '!=', False)], 'axm_seller_state') if officer else {}
        top_sellers = []
        if officer and not seller_id:
            sales = group_sum(SubOrder, window([('state', '!=', 'cancel')], 'date_order', start, False),
                              'seller_id', 'amount_untaxed')
            for partner in Partner.browse(sorted(sales, key=lambda k: sales[k], reverse=True)[:5]):
                top_sellers.append({'id': partner.id, 'name': partner.axm_shop_name or partner.name,
                                    'amount': sales[partner.id], 'rating': partner.axm_rating})

        pending = {}
        if officer:
            pending = {
                'sellers': Partner.search_count([('axm_seller_state', '=', 'pending')]),
                'products': Product.search_count([('axm_state', '=', 'pending')]),
                'stock': self.env['axm.stock.request'].sudo().search_count([('state', '=', 'requested')]),
                'payments': self.env['axm.payment'].sudo().search_count(
                    [('state', 'in', ['requested', 'progress', 'approved'])]),
                'reviews': self.env['axm.seller.review'].sudo().search_count([('state', '=', 'pending')]),
            }
        status = group_count(SubOrder, window([('seller_id', '=', seller_id)] if seller_id else [], 'date_order',
                                              start, False), 'state')
        recent = SubOrder.search(base, limit=8)
        seller = Partner.browse(seller_id) if seller_id else Partner
        balance = seller._axm_balances()[seller.id] if seller else None
        return {
            'officer': officer,
            'period': period if period in PERIODS else 'all',
            'seller_id': seller_id,
            'seller_name': (seller.axm_shop_name or seller.name) if seller else '',
            'currency': {'symbol': self.env.company.currency_id.symbol,
                         'position': self.env.company.currency_id.position},
            'cards': cards,
            'order_status': [{'state': key, 'label': label, 'count': status.get(key, 0)}
                             for key, label in self.env['axm.sub.order']._fields['state'].selection],
            'seller_states': [{'state': key, 'label': label, 'count': states.get(key, 0)}
                              for key, label in self.env['res.partner']._fields['axm_seller_state'].selection]
            if officer else [],
            'pending': pending,
            'top_products': top_products,
            'top_sellers': top_sellers,
            'balance': balance,
            'recent': [{'id': s.id, 'name': s.name, 'customer': s.partner_id.display_name,
                        'seller': s.seller_id.axm_shop_name or s.seller_id.name, 'amount': s.amount_total,
                        'state': s.state, 'state_label': dict(s._fields['state'].selection)[s.state],
                        'date': fields.Date.to_string(s.date_order.date()) if s.date_order else ''}
                       for s in recent],
            'sellers': [{'id': p.id, 'name': p.axm_shop_name or p.name}
                        for p in Partner.search([('axm_seller_state', '=', 'approved')], order='name', limit=200)]
            if officer else [],
        }
