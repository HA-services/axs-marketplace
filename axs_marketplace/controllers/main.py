"""Marketplace website: seller sign-up, seller list and shop pages, reviews, and the seller dashboard."""
import base64
import math
import re

from odoo import _, fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from ..models.tools import get_param, groups_field, storable_values

PAGE_SIZE = 12
IMAGE_TYPES = ('image/png', 'image/jpeg', 'image/webp', 'image/gif')
MAX_IMAGE = 5 * 1024 * 1024
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _image(file_storage):
    """Base64 image of an uploaded file, or None; refuses other types and large files."""
    if not file_storage or not file_storage.filename:
        return None
    if file_storage.mimetype not in IMAGE_TYPES:
        raise UserError(_('Images must be PNG, JPEG, WebP or GIF files.'))
    data = file_storage.read()
    if len(data) > MAX_IMAGE:
        raise UserError(_('Images must be smaller than 5 MB.'))
    return base64.b64encode(data).decode()


def _number(value, default=0.0):
    try:
        return float(str(value).replace(',', '.'))
    except (TypeError, ValueError):
        return default


class AxmMarketplace(http.Controller):

    # ------------------------------------------------------------------ helpers

    def _seller(self):
        """The seller of the current user (his commercial partner), if any."""
        if request.env.user._is_public():
            return request.env['res.partner']
        partner = request.env.user.partner_id.commercial_partner_id.sudo()
        return partner if partner.axm_seller_state else request.env['res.partner']

    def _approved_seller(self):
        seller = self._seller()
        if not seller or seller.axm_seller_state != 'approved':
            raise AccessError(_('Your seller account is not approved yet.'))
        return seller

    def _pager(self, url, total, page, args=None):
        website = getattr(request, 'website', None) or getattr(request.env, 'website', None) or request.env['website']
        return website.pager(url=url, total=total, page=page, step=PAGE_SIZE, url_args=args or {})

    def _public_seller(self, slug):
        seller = request.env['res.partner'].sudo().search(
            [('axm_shop_slug', '=', slug), ('axm_seller_state', '=', 'approved'), ('axm_shop_published', '=', True)],
            limit=1)
        if not seller:
            raise request.not_found()
        return seller

    def _render(self, template, values):
        seller = self._seller()
        values.setdefault('seller', seller)
        values.setdefault('error', request.params.get('error'))
        values.setdefault('message', request.params.get('message'))
        return request.render(template, values)

    def _back(self, url, message=None, error=None):
        params = []
        if message:
            params.append('message=%s' % _quote(message))
        if error:
            params.append('error=%s' % _quote(error))
        return request.redirect(url + ('?' + '&'.join(params) if params else ''))

    # ------------------------------------------------------------------ public pages

    @http.route('/sellers', type='http', auth='public', website=True, sitemap=True)
    def sellers(self, page=1, search='', **kwargs):
        Partner = request.env['res.partner'].sudo()
        domain = [('axm_seller_state', '=', 'approved'), ('axm_shop_published', '=', True)]
        if search:
            domain += ['|', ('axm_shop_name', 'ilike', search), ('name', 'ilike', search)]
        total = Partner.search_count(domain)
        page = max(1, int(page or 1))
        sellers = Partner.search(domain, order='axm_shop_name, name', limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
        return request.render('axs_marketplace.sellers_page', {
            'sellers': sellers, 'search': search, 'total': total,
            'pager': self._pager('/sellers', total, page, {'search': search} if search else {}),
        })

    @http.route('/seller/<string:slug>', type='http', auth='public', website=True, sitemap=False)
    def seller_shop(self, slug, page=1, **kwargs):
        seller = self._public_seller(slug)
        Product = request.env['product.template'].sudo()
        domain = [('axm_seller_id', '=', seller.id), ('axm_state', '=', 'approved'), ('is_published', '=', True),
                  ('sale_ok', '=', True)]
        total = Product.search_count(domain)
        page = max(1, int(page or 1))
        products = Product.search(domain, order='create_date desc', limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
        reviews = request.env['axm.seller.review'].sudo().search(
            [('seller_id', '=', seller.id), ('state', '=', 'published')], limit=30)
        user = request.env.user
        can_review = not user._is_public() \
            and user.partner_id.commercial_partner_id != seller \
            and not request.env['axm.seller.review'].sudo().search_count(
                [('seller_id', '=', seller.id), ('author_id', '=', user.partner_id.id)])
        votes = {}
        if not user._is_public() and reviews:
            for vote in request.env['axm.review.vote'].sudo().search(
                    [('review_id', 'in', reviews.ids), ('user_id', '=', user.id)]):
                votes[vote.review_id.id] = vote.helpful
        return request.render('axs_marketplace.seller_page', {
            'shop': seller, 'products': products, 'reviews': reviews, 'can_review': can_review,
            'votes': votes, 'total': total, 'pager': self._pager('/seller/%s' % slug, total, page),
            'message': kwargs.get('message'), 'error': kwargs.get('error'),
            'recommend': sum(1 for r in reviews if r.recommend),
        })

    @http.route(['/seller/<string:slug>/logo', '/seller/<string:slug>/banner'], type='http', auth='public',
                website=True, sitemap=False)
    def seller_image(self, slug, **kwargs):
        seller = self._public_seller(slug)
        field = 'axm_shop_banner' if request.httprequest.path.endswith('/banner') else 'avatar_256'
        if not seller[field]:
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(seller, field)
        return stream.get_response(max_age=3600)

    @http.route('/seller/<string:slug>/review', type='http', auth='user', website=True, methods=['POST'])
    def seller_review(self, slug, rating=5, title='', body='', recommend=None, **kwargs):
        seller = self._public_seller(slug)
        try:
            request.env['axm.seller.review']._axm_post(seller, request.env.user.partner_id, int(rating or 0), title,
                                                       body, bool(recommend))
        except (UserError, ValidationError, ValueError) as error:
            return request.redirect('/seller/%s?error=%s#reviews' % (slug, _quote(_message(error))))
        message = _('Thank you for your review.')
        if not get_param(request.env, 'review_auto_publish'):
            message = _('Thank you. Your review will appear after moderation.')
        return request.redirect('/seller/%s?message=%s#reviews' % (slug, _quote(message)))

    @http.route('/seller/review/<int:review_id>/vote', type='http', auth='user', website=True, methods=['POST'])
    def seller_review_vote(self, review_id, helpful='1', **kwargs):
        review = request.env['axm.seller.review'].sudo().browse(review_id).exists()
        if not review or review.state != 'published' or not review.seller_id.axm_shop_published:
            raise request.not_found()
        review._axm_vote(request.env.user, helpful == '1')
        return request.redirect('/seller/%s#review-%s' % (review.seller_id.axm_shop_slug, review.id))

    # ------------------------------------------------------------------ sign-up

    @http.route('/seller/signup', type='http', auth='public', website=True, sitemap=True, methods=['GET', 'POST'])
    def seller_signup(self, **post):
        user = request.env.user
        seller = self._seller()
        if seller:
            return request.redirect('/my/marketplace')
        if not user._is_public() and not user.share:
            return request.render('axs_marketplace.signup_page', {'internal': True, 'values': {}})
        values = {key: (post.get(key) or '').strip() for key in
                  ('name', 'email', 'shop_name', 'phone', 'description')}
        if request.httprequest.method != 'POST':
            return request.render('axs_marketplace.signup_page', {'values': values, 'public': user._is_public()})
        error = None
        if not values['shop_name']:
            error = _('Enter the name of your shop.')
        if user._is_public():
            if not values['name'] or not EMAIL.match(values['email']):
                error = _('Enter your name and a valid email address.')
            elif len(post.get('password') or '') < 8:
                error = _('Choose a password of at least 8 characters.')
            elif post.get('password') != post.get('confirm_password'):
                error = _('The passwords do not match.')
            elif request.env['res.users'].sudo().with_context(active_test=False).search_count(
                    [('login', '=ilike', values['email'])]):
                error = _('An account already exists with this email. Sign in first, then come back to this page.')
        if not post.get('terms'):
            error = error or _('Accept the marketplace terms.')
        if error:
            return request.render('axs_marketplace.signup_page', {'values': values, 'error': error,
                                                                 'public': user._is_public()})
        seller_values = {'axm_seller_state': 'new', 'axm_shop_name': values['shop_name'][:100],
                         'axm_shop_description': values['description'][:3000] or False}
        if values['phone']:
            seller_values['phone'] = values['phone'][:40]
        if user._is_public():
            portal = request.env.ref('base.group_portal')
            new_user = request.env['res.users'].sudo().with_context(no_reset_password=True).create({
                'name': values['name'][:100], 'login': values['email'].lower(), 'email': values['email'].lower(),
                'password': post['password'], groups_field(request.env): [(6, 0, portal.ids)],
            })
            partner = new_user.partner_id
        else:
            partner = user.partner_id.commercial_partner_id.sudo()
        partner.sudo().write(seller_values)
        partner.sudo().action_axm_submit()
        if user._is_public():
            return request.render('axs_marketplace.signup_done', {'email': values['email'].lower(),
                                                                 'approved': partner.axm_seller_state == 'approved'})
        return request.redirect('/my/marketplace')

    # ------------------------------------------------------------------ seller dashboard

    @http.route('/my/marketplace', type='http', auth='user', website=True)
    def dashboard(self, **kwargs):
        seller = self._seller()
        if not seller:
            return request.redirect('/seller/signup')
        values = {'page_name': 'dashboard'}
        if seller.axm_seller_state == 'approved':
            SubOrder = request.env['axm.sub.order'].sudo()
            Product = request.env['product.template'].sudo().with_context(active_test=False)
            values.update({
                'balance': seller._axm_balances()[seller.id],
                'counts': {
                    'approved': Product.search_count([('axm_seller_id', '=', seller.id), ('axm_state', '=', 'approved')]),
                    'pending': Product.search_count([('axm_seller_id', '=', seller.id), ('axm_state', '=', 'pending')]),
                    'to_process': SubOrder.search_count([('seller_id', '=', seller.id),
                                                         ('state', 'in', ['new', 'approved'])]),
                    'stock': request.env['axm.stock.request'].sudo().search_count(
                        [('seller_id', '=', seller.id), ('state', '=', 'requested')]),
                },
                'orders': SubOrder.search([('seller_id', '=', seller.id)], limit=5),
                'low_stock': Product.search([('axm_seller_id', '=', seller.id), ('axm_state', '=', 'approved'),
                                             ('active', '=', True)]).filtered(
                    lambda p: p._axm_is_storable() and p.qty_available <= seller._axm_low_stock_qty())[:5],
            })
        return self._render('axs_marketplace.portal_dashboard', values)

    # products

    def _own_product(self, seller, product_id):
        product = request.env['product.template'].sudo().with_context(active_test=False).browse(int(product_id)).exists()
        if not product or product.axm_seller_id != seller:
            raise request.not_found()
        return product

    @http.route('/my/marketplace/products', type='http', auth='user', website=True)
    def products(self, page=1, state='', **kwargs):
        seller = self._approved_seller()
        Product = request.env['product.template'].sudo().with_context(active_test=False)
        domain = [('axm_seller_id', '=', seller.id)]
        if state in ('draft', 'pending', 'approved', 'rejected'):
            domain.append(('axm_state', '=', state))
        total = Product.search_count(domain)
        page = max(1, int(page or 1))
        products = Product.search(domain, order='create_date desc, id desc', limit=PAGE_SIZE,
                                  offset=(page - 1) * PAGE_SIZE)
        return self._render('axs_marketplace.portal_products', {
            'page_name': 'products', 'products': products, 'state': state, 'total': total,
            'pager': self._pager('/my/marketplace/products', total, page, {'state': state} if state else {}),
        })

    @http.route(['/my/marketplace/product/new', '/my/marketplace/product/<int:product_id>'], type='http', auth='user',
                website=True, methods=['GET', 'POST'])
    def product_form(self, product_id=None, **post):
        seller = self._approved_seller()
        product = self._own_product(seller, product_id) if product_id else request.env['product.template']
        categories = request.env['product.public.category'].sudo().search([], order='name')
        if request.httprequest.method == 'POST':
            try:
                name = (post.get('name') or '').strip()
                price = _number(post.get('price'), -1)
                if not name:
                    raise UserError(_('Enter the product name.'))
                if price < 0:
                    raise UserError(_('Enter a valid price.'))
                values = {'name': name[:200], 'list_price': price,
                          'description_sale': (post.get('description') or '').strip()[:5000] or False,
                          'default_code': (post.get('reference') or '').strip()[:60] or False}
                category = post.get('category')
                if category and category.isdigit() and int(category) in categories.ids:
                    values['public_categ_ids'] = [(6, 0, [int(category)])]
                elif 'category' in post:
                    values['public_categ_ids'] = [(5, 0, 0)]
                image = _image(request.httprequest.files.get('image'))
                if image:
                    values['image_1920'] = image
                if product:
                    if product.axm_state == 'approved':
                        # changes to an approved product go back to review
                        values.update({'axm_state': 'pending', 'is_published': False})
                    product.write(values)
                    if product.axm_state == 'pending' and get_param(request.env, 'auto_approve_product'):
                        product._axm_approve()
                else:
                    values.update(storable_values(), axm_seller_id=seller.id, axm_state='draft', sale_ok=True)
                    product = request.env['product.template'].sudo().create(values)
                if post.get('submit') and product.axm_state in ('draft', 'rejected'):
                    product.action_axm_submit()
            except (UserError, ValidationError) as error:
                return self._render('axs_marketplace.portal_product_form', {
                    'page_name': 'products', 'product': product, 'categories': categories, 'post': post,
                    'error': _message(error)})
            return self._back('/my/marketplace/product/%s' % product.id, message=_('Product saved.'))
        requests = request.env['axm.stock.request'].sudo().search([('product_tmpl_id', '=', product.id)], limit=5) \
            if product else []
        return self._render('axs_marketplace.portal_product_form', {
            'page_name': 'products', 'product': product, 'categories': categories, 'post': {}, 'requests': requests})

    @http.route('/my/marketplace/product/<int:product_id>/image', type='http', auth='user', website=True)
    def product_image(self, product_id, **kwargs):
        seller = self._approved_seller()
        product = self._own_product(seller, product_id)
        stream = request.env['ir.binary']._get_image_stream_from(product, 'image_256',
                                                                 placeholder='web/static/img/placeholder.png')
        return stream.get_response()

    @http.route('/my/marketplace/product/<int:product_id>/<string:action>', type='http', auth='user', website=True,
                methods=['POST'])
    def product_action(self, product_id, action, **post):
        seller = self._approved_seller()
        product = self._own_product(seller, product_id)
        url = '/my/marketplace/product/%s' % product.id
        try:
            if action == 'submit':
                product.action_axm_submit()
                message = _('Product sent for approval.')
            elif action == 'archive':
                product.write({'active': not product.active, 'is_published': False})
                message = _('Product archived.') if not product.active else _('Product restored.')
            elif action == 'stock':
                stock = request.env['axm.stock.request'].sudo().create({
                    'seller_id': seller.id, 'product_tmpl_id': product.id, 'quantity': _number(post.get('quantity')),
                    'note': (post.get('note') or '')[:500] or False})
                stock.action_axm_request()
                message = _('Stock request sent.')
            else:
                raise request.not_found()
        except (UserError, ValidationError) as error:
            return self._back(url, error=_message(error))
        return self._back(url, message=message)

    # orders

    def _own_order(self, seller, order_id):
        order = request.env['axm.sub.order'].sudo().browse(int(order_id)).exists()
        if not order or order.seller_id != seller:
            raise request.not_found()
        return order

    @http.route('/my/marketplace/orders', type='http', auth='user', website=True)
    def orders(self, page=1, state='', **kwargs):
        seller = self._approved_seller()
        SubOrder = request.env['axm.sub.order'].sudo()
        domain = [('seller_id', '=', seller.id)]
        if state in dict(SubOrder._fields['state'].selection):
            domain.append(('state', '=', state))
        total = SubOrder.search_count(domain)
        page = max(1, int(page or 1))
        orders = SubOrder.search(domain, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
        return self._render('axs_marketplace.portal_orders', {
            'page_name': 'orders', 'orders': orders, 'state': state, 'total': total,
            'states': SubOrder._fields['state'].selection,
            'pager': self._pager('/my/marketplace/orders', total, page, {'state': state} if state else {}),
        })

    @http.route('/my/marketplace/order/<int:order_id>', type='http', auth='user', website=True)
    def order(self, order_id, **kwargs):
        seller = self._approved_seller()
        order = self._own_order(seller, order_id)
        return self._render('axs_marketplace.portal_order', {'page_name': 'orders', 'order': order})

    @http.route('/my/marketplace/order/<int:order_id>/<string:action>', type='http', auth='user', website=True,
                methods=['POST'])
    def order_action(self, order_id, action, **post):
        seller = self._approved_seller()
        # sudo for the access rights, with the rules of a seller (not of an officer)
        order = self._own_order(seller, order_id).with_context(axm_as_seller=True)
        actions = {'accept': lambda: order.action_axm_accept(),
                   'ship': lambda: order.action_axm_ship(post.get('tracking_ref', '')),
                   'done': lambda: order.action_axm_done(),
                   'cancel': lambda: order.action_axm_cancel()}
        if action not in actions:
            raise request.not_found()
        try:
            actions[action]()
        except (UserError, ValidationError, AccessError) as error:
            return self._back('/my/marketplace/order/%s' % order.id, error=_message(error))
        return self._back('/my/marketplace/order/%s' % order.id, message=_('Order updated.'))

    @http.route('/my/marketplace/order/<int:order_id>/pdf', type='http', auth='user', website=True)
    def order_pdf(self, order_id, **kwargs):
        seller = self._approved_seller()
        order = self._own_order(seller, order_id)
        pdf = request.env['ir.actions.report'].sudo()._render_qweb_pdf('axs_marketplace.action_report_sub_order',
                                                                       order.ids)[0]
        filename = 'Seller Order - %s.pdf' % order.name.replace('/', '-')
        return request.make_response(pdf, headers=[('Content-Type', 'application/pdf'),
                                                   ('Content-Disposition', 'attachment; filename="%s"' % filename)])

    # stock

    @http.route('/my/marketplace/stock', type='http', auth='user', website=True, methods=['GET', 'POST'])
    def stock(self, page=1, **post):
        seller = self._approved_seller()
        Request = request.env['axm.stock.request'].sudo()
        products = request.env['product.template'].sudo().search(
            [('axm_seller_id', '=', seller.id), ('axm_state', 'in', ['pending', 'approved'])], order='name')
        if request.httprequest.method == 'POST':
            try:
                product_id = int(post.get('product_id') or 0)
                if product_id not in products.ids:
                    raise UserError(_('Choose one of your products.'))
                Request.create({'seller_id': seller.id, 'product_tmpl_id': product_id,
                                'quantity': _number(post.get('quantity')),
                                'note': (post.get('note') or '')[:500] or False}).action_axm_request()
            except (UserError, ValidationError, ValueError) as error:
                return self._back('/my/marketplace/stock', error=_message(error))
            return self._back('/my/marketplace/stock', message=_('Stock request sent.'))
        domain = [('seller_id', '=', seller.id)]
        total = Request.search_count(domain)
        page = max(1, int(page or 1))
        requests = Request.search(domain, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
        return self._render('axs_marketplace.portal_stock', {
            'page_name': 'stock', 'requests': requests, 'products': products,
            'pager': self._pager('/my/marketplace/stock', total, page)})

    # payments

    @http.route('/my/marketplace/payments', type='http', auth='user', website=True, methods=['GET', 'POST'])
    def payments(self, page=1, **post):
        seller = self._approved_seller()
        Payment = request.env['axm.payment'].sudo()
        if request.httprequest.method == 'POST':
            try:
                Payment._axm_request(seller, _number(post.get('amount')), (post.get('note') or '')[:500] or False)
            except (UserError, ValidationError) as error:
                return self._back('/my/marketplace/payments', error=_message(error))
            return self._back('/my/marketplace/payments', message=_('Payment requested.'))
        domain = [('seller_id', '=', seller.id)]
        total = Payment.search_count(domain)
        page = max(1, int(page or 1))
        return self._render('axs_marketplace.portal_payments', {
            'page_name': 'payments', 'balance': seller._axm_balances()[seller.id],
            'payments': Payment.search(domain, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE),
            'minimum': get_param(request.env, 'payment_min'), 'hold_days': get_param(request.env, 'payment_hold_days'),
            'currency': request.env.company.currency_id,
            'pager': self._pager('/my/marketplace/payments', total, page)})

    # profile

    @http.route('/my/marketplace/profile', type='http', auth='user', website=True, methods=['GET', 'POST'])
    def profile(self, **post):
        seller = self._seller()
        if not seller:
            return request.redirect('/seller/signup')
        if request.httprequest.method == 'POST':
            try:
                values = {key: (post.get(key) or '').strip()[:500] or False for key in
                          ('axm_shop_tagline', 'axm_facebook', 'axm_instagram', 'axm_linkedin', 'axm_x',
                           'axm_youtube', 'website', 'phone')}
                values['axm_shop_name'] = (post.get('axm_shop_name') or '').strip()[:100] or seller.axm_shop_name
                values['axm_shop_description'] = (post.get('axm_shop_description') or '').strip()[:3000] or False
                slug = (post.get('axm_shop_slug') or '').strip().lower()
                if slug and slug != seller.axm_shop_slug:
                    if request.env['res.partner'].sudo().search_count(
                            [('axm_shop_slug', '=', slug), ('id', '!=', seller.id)]):
                        raise UserError(_('This shop address is already taken.'))
                    values['axm_shop_slug'] = slug
                logo = _image(request.httprequest.files.get('logo'))
                if logo:
                    values['image_1920'] = logo
                banner = _image(request.httprequest.files.get('banner'))
                if banner:
                    values['axm_shop_banner'] = banner
                seller.write(values)
            except (UserError, ValidationError) as error:
                return self._back('/my/marketplace/profile', error=_message(error))
            return self._back('/my/marketplace/profile', message=_('Profile saved.'))
        return self._render('axs_marketplace.portal_profile', {'page_name': 'profile'})

    # bulk upload

    @http.route('/my/marketplace/upload', type='http', auth='user', website=True, methods=['GET', 'POST'])
    def upload(self, **post):
        seller = self._approved_seller()
        Upload = request.env['axm.upload'].sudo()
        if request.httprequest.method == 'POST':
            upload_file = request.httprequest.files.get('file')
            upload_type = post.get('upload_type')
            try:
                if upload_type not in ('product', 'stock'):
                    raise UserError(_('Choose what the file contains.'))
                if not upload_file or not upload_file.filename:
                    raise UserError(_('Choose a file.'))
                name = upload_file.filename
                if not name.lower().endswith(('.csv', '.zip')) or (upload_type == 'stock' and name.lower().endswith('.zip')):
                    raise UserError(_('Upload a CSV file, or a ZIP file with a CSV file and images for products.'))
                content = upload_file.read()
                if len(content) > 30 * 1024 * 1024:
                    raise UserError(_('Files must be smaller than 30 MB.'))
                result = Upload._axm_import(seller, upload_type, content, name)
            except (UserError, ValidationError) as error:
                return self._back('/my/marketplace/upload', error=_message(error))
            message = _('%(created)s created, %(errors)s errors.', created=result.created_count,
                        errors=result.error_count)
            return self._back('/my/marketplace/upload', message=message)
        return self._render('axs_marketplace.portal_upload', {
            'page_name': 'upload', 'uploads': Upload.search([('seller_id', '=', seller.id)], limit=20)})


def _quote(text):
    from urllib.parse import quote
    return quote(str(text or ''))


def _message(error):
    args = getattr(error, 'args', None)
    return str(args[0]) if args else str(error)
