import base64
import io
import zipfile
from datetime import timedelta

from odoo import fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged

from odoo.addons.axs_marketplace.models.tools import MAJOR, groups_field, set_param, storable_values

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')


@tagged('post_install', '-at_install', 'axs_marketplace')
class TestMarketplace(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_create_nolog=True))
        for key, value in (('seller_user_type', 'portal'), ('auto_approve_seller', 'False'),
                           ('auto_approve_product', 'False'), ('auto_approve_stock', 'False'), ('commission', '10'),
                           ('payment_min', '50'), ('payment_hold_days', '7'), ('auto_payout', 'False'),
                           ('review_auto_publish', 'True'), ('low_stock_qty', '5')):
            set_param(cls.env, key, value)
        field = groups_field(cls.env)
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        portal = cls.env.ref('base.group_portal')
        cls.officer = Users.create({'name': 'MP Officer', 'login': 'axm_officer', 'password': 'axm_officer_pw1',
                                    'email': 'officer@example.com',
                                    field: [(6, 0, [cls.env.ref('axs_marketplace.group_officer').id])]})
        cls.seller_user = Users.create({'name': 'Anna Seller', 'login': 'axm_seller', 'password': 'axm_seller_pw1',
                                        'email': 'anna@example.com', field: [(6, 0, portal.ids)]})
        cls.other_user = Users.create({'name': 'Ben Seller', 'login': 'axm_seller2', 'password': 'axm_seller2_pw',
                                       'email': 'ben@example.com', field: [(6, 0, portal.ids)]})
        cls.customer_user = Users.create({'name': 'Carla Customer', 'login': 'axm_customer',
                                          'password': 'axm_customer_pw', 'email': 'carla@example.com',
                                          field: [(6, 0, portal.ids)]})
        cls.seller = cls.seller_user.partner_id
        cls.seller.write({'axm_seller_state': 'approved', 'axm_shop_name': 'Anna Ceramics',
                          'axm_seller_since': fields.Date.today()})
        cls.other = cls.other_user.partner_id
        cls.other.write({'axm_seller_state': 'approved', 'axm_shop_name': 'Ben Wood',
                         'axm_commission_custom': True, 'axm_commission': 20})
        cls.customer = cls.customer_user.partner_id
        cls.product = cls._product('Blue Mug', 20.0, cls.seller)
        cls.other_product = cls._product('Oak Board', 50.0, cls.other)
        cls.house_product = cls.env['product.product'].create({'name': 'House Product', 'list_price': 10.0})

    @classmethod
    def _product(cls, name, price, seller, state='approved'):
        template = cls.env['product.template'].sudo().create(dict(storable_values(), name=name, list_price=price,
                                                                  axm_seller_id=seller.id, axm_state='draft'))
        if state == 'approved':
            template._axm_approve()
        return template

    def _order(self, lines):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': qty, 'price_unit': price})
                           for product, qty, price in lines],
        })
        order.action_confirm()
        return order

    # ------------------------------------------------------------------ sellers

    def test_seller_workflow(self):
        partner = self.env['res.partner'].create({'name': 'Dana Shop', 'email': 'dana@example.com',
                                                  'axm_seller_state': 'new', 'axm_shop_name': 'Anna Ceramics'})
        self.assertTrue(partner.axm_shop_slug.startswith('anna-ceramics'))
        self.assertNotEqual(partner.axm_shop_slug, self.seller.axm_shop_slug, 'shop addresses are unique')
        partner.action_axm_submit()
        self.assertEqual(partner.axm_seller_state, 'pending')
        self.assertTrue(self.env['mail.mail'].search([('subject', 'ilike', 'New seller request')]))
        with self.assertRaises(UserError):
            partner.with_user(self.customer_user).action_axm_approve()
        reason = self.env.ref('axs_marketplace.reason_documents')
        wizard_action = partner.with_user(self.officer).action_axm_open_deny()
        wizard = self.env['axm.reject.wizard'].browse(wizard_action['res_id'])
        wizard.write({'reason_id': reason.id, 'note': 'Send the company registration.'})
        wizard.with_user(self.officer).action_confirm()
        self.assertEqual((partner.axm_seller_state, partner.axm_deny_reason_id), ('denied', reason))
        partner.with_user(self.officer).action_axm_approve()
        self.assertEqual(partner.axm_seller_state, 'approved')
        self.assertFalse(partner.axm_deny_reason_id)
        self.assertTrue(partner.axm_seller_since)
        # automatic approval
        set_param(self.env, 'auto_approve_seller', 'True')
        auto = self.env['res.partner'].create({'name': 'Auto Shop', 'axm_seller_state': 'new'})
        auto.action_axm_submit()
        self.assertEqual(auto.axm_seller_state, 'approved')
        with self.assertRaises(ValidationError):
            auto.write({'axm_commission': 150})
        with self.assertRaises(ValidationError):
            auto.write({'axm_shop_slug': self.seller.axm_shop_slug})
        auto.write({'axm_shop_slug': 'My Shop!'})
        self.assertEqual(auto.axm_shop_slug, 'my-shop')

    def test_internal_seller_access(self):
        set_param(self.env, 'seller_user_type', 'internal')
        field = groups_field(self.env)
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Inge Internal', 'login': 'axm_internal', 'email': 'inge@example.com',
            field: [(6, 0, self.env.ref('base.group_portal').ids)]})
        partner = user.partner_id
        partner.write({'axm_seller_state': 'pending', 'axm_shop_name': 'Inge Studio'})
        partner.with_user(self.officer).action_axm_approve()
        self.assertTrue(user.has_group('axs_marketplace.group_seller'))
        self.assertTrue(user.has_group('base.group_user'))
        self.assertFalse(user.share)
        Product = self.env['product.template'].with_user(user)
        mine = Product.create({'name': 'Inge Vase', 'list_price': 30, 'axm_state': 'approved',
                               'axm_seller_id': self.seller.id})
        self.assertEqual((mine.axm_seller_id, mine.axm_state), (partner, 'draft'),
                         'sellers create their own products, as drafts')
        with self.assertRaises(UserError):
            mine.write({'axm_state': 'approved'})
        with self.assertRaises(UserError):
            mine.write({'is_published': True})
        with self.assertRaises(AccessError):
            self.product.with_user(user).write({'list_price': 1})
        if MAJOR < 20:
            self.assertNotIn(self.product, Product.search([]), 'other sellers products are hidden')
        mine.action_axm_submit()
        self.assertEqual(mine.axm_state, 'pending')
        order = self._order([(self.product.product_variant_id, 1, 20.0)])
        SubOrder = self.env['axm.sub.order'].with_user(user)
        self.assertFalse(SubOrder.search([]), 'no order of another seller')
        with self.assertRaises(AccessError):
            order.axm_sub_order_ids.with_user(user).read(['name'])
        request = self.env['axm.stock.request'].with_user(user).create({'product_tmpl_id': mine.id, 'quantity': 3})
        self.assertEqual(request.seller_id, partner)
        with self.assertRaises(UserError):
            request.action_axm_approve()
        data = self.env['axm.dashboard'].with_user(user).axm_data('month', self.seller.id)
        self.assertEqual(data['seller_id'], partner.id, 'sellers only see their own figures')
        self.assertFalse(data['officer'])

    # ------------------------------------------------------------------ products and stock

    def test_products(self):
        draft = self._product('Green Bowl', 15.0, self.seller, state='draft')
        self.assertFalse(draft.is_published)
        with self.assertRaises(UserError):
            draft.write({'is_published': True})
        draft.action_axm_submit()
        self.assertEqual(draft.axm_state, 'pending')
        with self.assertRaises(UserError):
            draft.with_user(self.customer_user).action_axm_approve()
        draft.with_user(self.officer).action_axm_approve()
        self.assertEqual(draft.axm_state, 'approved')
        self.assertTrue(draft.is_published)
        reason = self.env.ref('axs_marketplace.reason_images')
        draft.with_user(self.officer).action_axm_reject(reason=reason.id, note='Use a white background.')
        self.assertEqual((draft.axm_state, draft.is_published, draft.axm_reject_reason_id), ('rejected', False, reason))
        draft.action_axm_reset()
        self.assertEqual(draft.axm_state, 'draft')
        set_param(self.env, 'auto_approve_product', 'True')
        draft.action_axm_submit()
        self.assertEqual(draft.axm_state, 'approved')

    def test_stock_requests(self):
        Request = self.env['axm.stock.request']
        before = self.product.qty_available
        request = Request.create({'seller_id': self.seller.id, 'product_tmpl_id': self.product.id, 'quantity': 12})
        request.action_axm_request()
        self.assertEqual(request.state, 'requested')
        request.with_user(self.officer).action_axm_approve()
        self.assertEqual(request.state, 'approved')
        self.product.invalidate_recordset() if hasattr(self.product, 'invalidate_recordset') else None
        self.assertEqual(self.product.qty_available, before + 12)
        with self.assertRaises(ValidationError):
            Request.create({'seller_id': self.seller.id, 'product_tmpl_id': self.other_product.id, 'quantity': 1})
        with self.assertRaises(ValidationError):
            Request.create({'seller_id': self.seller.id, 'product_tmpl_id': self.product.id, 'quantity': 0})
        rejected = Request.create({'seller_id': self.seller.id, 'product_tmpl_id': self.product.id, 'quantity': 3})
        rejected.action_axm_request()
        rejected.with_user(self.officer).action_axm_reject(reason=self.env.ref('axs_marketplace.reason_quantity').id)
        self.assertEqual(rejected.state, 'rejected')
        set_param(self.env, 'auto_approve_stock', 'True')
        auto = Request.create({'seller_id': self.seller.id, 'product_tmpl_id': self.product.id, 'quantity': 2})
        auto.action_axm_request()
        self.assertEqual(auto.state, 'approved')
        # low stock alert: once a day
        low = self._product('Tiny Cup', 5.0, self.seller)
        alerted = self.env['product.template']._axm_cron_low_stock()
        self.assertIn(low, alerted)
        self.assertNotIn(self.product, alerted)
        self.assertNotIn(low, self.env['product.template']._axm_cron_low_stock(), 'not twice the same day')

    # ------------------------------------------------------------------ orders, commission, payments

    def test_orders_and_commission(self):
        order = self._order([(self.product.product_variant_id, 2, 20.0), (self.other_product.product_variant_id, 1, 50.0),
                             (self.house_product, 1, 10.0)])
        subs = order.axm_sub_order_ids
        self.assertEqual(len(subs), 2, 'one seller order per seller, none for house products')
        anna = subs.filtered(lambda s: s.seller_id == self.seller)
        ben = subs.filtered(lambda s: s.seller_id == self.other)
        self.assertEqual((anna.amount_untaxed, anna.commission_rate, anna.commission_amount, anna.seller_amount),
                         (40.0, 10.0, 4.0, 36.0))
        self.assertEqual((ben.commission_rate, ben.commission_amount, ben.seller_amount), (20.0, 10.0, 40.0),
                         'seller commission')
        self.assertTrue(anna.name.startswith('SO/MP/'))
        self.assertTrue(self.env['mail.mail'].search([('subject', '=', 'New order %s' % anna.name)]))
        order._axm_create_sub_orders()
        self.assertEqual(len(order.axm_sub_order_ids), 2, 'created once')
        # the seller moves his order along
        as_seller = anna.with_context(axm_as_seller=True)
        with self.assertRaises(UserError):
            ben.with_user(self.seller_user).sudo().with_context(axm_as_seller=True).action_axm_accept()
        as_seller.with_user(self.seller_user).sudo().action_axm_accept()
        self.assertEqual(anna.state, 'approved')
        anna.with_user(self.seller_user).sudo().with_context(axm_as_seller=True).action_axm_ship('TRACK-1')
        self.assertEqual((anna.state, anna.tracking_ref), ('shipped', 'TRACK-1'))
        with self.assertRaises(UserError):
            anna.with_user(self.seller_user).sudo().with_context(axm_as_seller=True).action_axm_cancel()
        with self.assertRaises(UserError):
            anna.action_axm_accept()
        anna.with_user(self.seller_user).sudo().with_context(axm_as_seller=True).action_axm_done()
        self.assertEqual(anna.state, 'done')
        self.assertTrue(anna.done_date)
        pdf = self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf('axs_marketplace.action_report_sub_order', anna.ids)[0]
        self.assertTrue(pdf.startswith(b'%PDF'))
        # cancelling the customer order cancels the open seller orders, not the delivered ones
        order._action_cancel()
        self.assertEqual((anna.state, ben.state), ('done', 'cancel'))

    def test_balances_and_payments(self):
        order = self._order([(self.product.product_variant_id, 5, 20.0)])
        sub = order.axm_sub_order_ids
        sub.write({'state': 'done', 'done_date': fields.Datetime.now()})
        values = self.seller._axm_balances()[self.seller.id]
        self.assertEqual((values['earned'], values['waiting'], values['available']), (90.0, 90.0, 0.0),
                         'waiting period')
        sub.write({'done_date': fields.Datetime.now() - timedelta(days=8)})
        values = self.seller._axm_balances()[self.seller.id]
        self.assertEqual((values['waiting'], values['available']), (0.0, 90.0))
        Payment = self.env['axm.payment']
        with self.assertRaises(UserError):
            Payment._axm_request(self.seller, 20)
        with self.assertRaises(UserError):
            Payment._axm_request(self.seller, 100)
        payment = Payment._axm_request(self.seller, 60)
        self.assertEqual(payment.state, 'requested')
        self.assertEqual(self.seller._axm_balances()[self.seller.id]['available'], 30.0)
        with self.assertRaises(UserError):
            payment.with_user(self.customer_user).action_axm_approve()
        payment.with_user(self.officer).action_axm_progress()
        payment.with_user(self.officer).action_axm_approve()
        with self.assertRaises(UserError):
            payment.with_user(self.officer).action_axm_progress()
        payment.with_user(self.officer).write({'payment_ref': 'BANK-42'})
        payment.with_user(self.officer).action_axm_paid()
        self.assertEqual(payment.state, 'paid')
        self.assertTrue(payment.payment_date)
        self.assertEqual(self.seller.axm_paid, 60.0)
        # monthly requests
        self.assertFalse(Payment._axm_cron_monthly())
        set_param(self.env, 'auto_payout', 'True')
        set_param(self.env, 'payment_min', '20')
        created = Payment._axm_cron_monthly()
        mine = created.filtered(lambda p: p.seller_id == self.seller)
        self.assertEqual((mine.amount, mine.automatic), (30.0, True))

    # ------------------------------------------------------------------ reviews and uploads

    def test_reviews(self):
        Review = self.env['axm.seller.review']
        review = Review._axm_post(self.seller, self.customer, 4, 'Lovely mugs', 'Fast delivery.')
        self.assertEqual(review.state, 'published')
        with self.assertRaises(UserError):
            Review._axm_post(self.seller, self.customer, 5, 'Again', 'Second review.')
        with self.assertRaises(UserError):
            Review._axm_post(self.seller, self.seller, 5, 'Mine', 'My own shop.')
        with self.assertRaises(ValidationError):
            Review._axm_post(self.other, self.customer, 9, 'Too much', 'Rating out of range.')
        Review._axm_post(self.seller, self.other, 2, 'Slow', 'Took two weeks.')
        self.seller.invalidate_recordset() if hasattr(self.seller, 'invalidate_recordset') else None
        self.assertEqual((self.seller.axm_rating, self.seller.axm_review_count), (3.0, 2))
        review._axm_vote(self.customer_user, True)
        review._axm_vote(self.other_user, True)
        self.assertEqual((review.helpful_count, review.unhelpful_count), (2, 0))
        review._axm_vote(self.other_user, False)
        self.assertEqual((review.helpful_count, review.unhelpful_count), (1, 1), 'one vote per user, changeable')
        set_param(self.env, 'review_auto_publish', 'False')
        pending = Review._axm_post(self.other, self.customer, 5, 'Great wood', 'Solid boards.')
        self.assertEqual(pending.state, 'pending')
        with self.assertRaises(UserError):
            pending._axm_vote(self.customer_user, True)

    def test_bulk_upload(self):
        Upload = self.env['axm.upload']
        csv_text = ('name,price,description,category,quantity,reference,image\n'
                    'Sand Plate,12.5,Stoneware plate,,4,PLT-1,\n'
                    ',3,No name,,,,\n'
                    'Bad Price,abc,,,,,\n')
        result = Upload._axm_import(self.seller, 'product', csv_text.encode(), 'products.csv')
        self.assertEqual((result.created_count, result.error_count), (1, 2))
        self.assertIn('Line 3', result.errors)
        plate = self.env['product.template'].search([('default_code', '=', 'PLT-1')])
        self.assertEqual((plate.axm_seller_id, plate.axm_state), (self.seller, 'pending'))
        self.assertTrue(self.env['axm.stock.request'].search([('product_tmpl_id', '=', plate.id),
                                                               ('quantity', '=', 4)]))
        # ZIP with an image
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('products.csv', 'name,price,image\nPhoto Cup,9,cup.png\nMissing Pic,9,none.png\n')
            archive.writestr('images/cup.png', PNG)
        result = Upload._axm_import(self.seller, 'product', buffer.getvalue(), 'products.zip')
        self.assertEqual((result.created_count, result.error_count), (1, 1))
        self.assertTrue(self.env['product.template'].search([('name', '=', 'Photo Cup')]).image_1920)
        # stock quantities
        stock_csv = 'reference,name,quantity\nPLT-1,,6\n,Blue Mug,2\n,Oak Board,3\n'
        result = Upload._axm_import(self.seller, 'stock', stock_csv.encode(), 'stock.csv')
        self.assertEqual((result.created_count, result.error_count), (2, 1), 'not the products of another seller')
        with self.assertRaises(UserError):
            Upload._axm_import(self.seller, 'product', b'not a zip', 'broken.zip')
        with self.assertRaises(UserError):
            Upload._axm_import(self.env['res.partner'].create({'name': 'Nobody'}), 'product', b'name\nX\n', 'x.csv')

    # ------------------------------------------------------------------ dashboard

    def test_dashboard(self):
        order = self._order([(self.product.product_variant_id, 1, 20.0), (self.other_product.product_variant_id, 1, 50.0)])
        self.assertTrue(order.axm_sub_order_ids)
        data = self.env['axm.dashboard'].with_user(self.officer).axm_data('month')
        cards = {c['key']: c['value'] for c in data['cards']}
        self.assertGreaterEqual(cards['orders'], 2)
        self.assertGreaterEqual(cards['sales'], 70.0)
        self.assertTrue(data['officer'])
        self.assertIn('payments', data['pending'])
        one = self.env['axm.dashboard'].with_user(self.officer).axm_data('all', self.other.id)
        self.assertEqual({c['key']: c['value'] for c in one['cards']}['sales'],
                         sum(self.env['axm.sub.order'].search([('seller_id', '=', self.other.id),
                                                               ('state', '!=', 'cancel')]).mapped('amount_untaxed')))
        self.assertTrue(any('Oak Board' in p['name'] for p in one['top_products']))
        self.assertEqual(one['balance']['sales'], self.other._axm_balances()[self.other.id]['sales'])
        with self.assertRaises(AccessError):
            self.env['axm.dashboard'].with_user(self.customer_user).axm_data()

    # ------------------------------------------------------------------ settings

    def test_settings(self):
        settings = self.env['res.config.settings'].create({})
        self.assertEqual((settings.axm_commission, settings.axm_review_auto_publish, settings.axm_mail_order),
                         (10.0, True, True))
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        settings.write({'axm_commission': 0, 'axm_mail_order': False, 'axm_review_auto_publish': False,
                        'axm_payment_hold_days': 0, 'axm_auto_approve_product': True,
                        'axm_seller_user_type': 'internal', 'axm_warehouse_id': warehouse.id})
        settings.execute()
        again = self.env['res.config.settings'].create({})
        self.assertEqual((again.axm_commission, again.axm_mail_order, again.axm_review_auto_publish,
                          again.axm_payment_hold_days, again.axm_auto_approve_product, again.axm_seller_user_type,
                          again.axm_warehouse_id), (0.0, False, False, 0, True, 'internal', warehouse),
                         'settings that are on by default can be turned off, numbers can be zero')
        order = self._order([(self.product.product_variant_id, 1, 20.0)])
        self.assertEqual(order.axm_sub_order_ids.commission_amount, 0.0)
        self.assertFalse(self.env['mail.mail'].search([('subject', '=', 'New order %s' % order.axm_sub_order_ids.name)]),
                         'order emails turned off')
        self.assertEqual(self.env['axm.seller.review']._axm_post(self.seller, self.customer, 5, 'Fine', 'Good.').state,
                         'pending')

    # ------------------------------------------------------------------ website

    def test_website_pages(self):
        page = self.url_open('/sellers').text
        self.assertIn('Anna Ceramics', page)
        page = self.url_open('/seller/%s' % self.seller.axm_shop_slug).text
        self.assertIn('Blue Mug', page)
        self.assertIn('Write a review', page)
        self.seller.axm_shop_published = False
        self.assertEqual(self.url_open('/seller/%s' % self.seller.axm_shop_slug).status_code, 404)
        self.seller.axm_shop_published = True
        pending = self.env['res.partner'].create({'name': 'Pending Shop', 'axm_seller_state': 'pending'})
        self.assertEqual(self.url_open('/seller/%s' % pending.axm_shop_slug).status_code, 404)
        product_page = self.url_open(self.product.website_url).text
        self.assertIn('o_axm_sold_by', product_page)
        self.assertIn('Anna Ceramics', product_page)
        self.assertIn('/seller/%s/logo' % self.seller.axm_shop_slug, product_page)
        self.assertEqual(self.url_open('/seller/%s/logo' % self.seller.axm_shop_slug).status_code, 200)
        self.assertIn('Sell on our marketplace', self.url_open('/seller/signup').text)
        order = self._order([(self.product.product_variant_id, 1, 20.0), (self.other_product.product_variant_id, 1, 50.0)])
        mine = order.axm_sub_order_ids.filtered(lambda s: s.seller_id == self.seller)
        theirs = order.axm_sub_order_ids - mine
        self.authenticate('axm_seller', 'axm_seller_pw1')
        for url in ('/my/marketplace', '/my/marketplace/products', '/my/marketplace/orders',
                    '/my/marketplace/order/%s' % mine.id, '/my/marketplace/stock', '/my/marketplace/payments',
                    '/my/marketplace/profile', '/my/marketplace/upload', '/my/marketplace/product/%s' % self.product.id):
            response = self.url_open(url)
            self.assertEqual(response.status_code, 200, url)
        orders_page = self.url_open('/my/marketplace/orders').text
        self.assertIn(mine.name, orders_page)
        self.assertRegex(orders_page, r'o_axm_badge_new">\s*New\s*<', 'status badges are rendered')
        self.assertEqual(self.url_open('/my/marketplace/order/%s' % theirs.id).status_code, 404,
                         'the order of another seller')
        self.assertEqual(self.url_open('/my/marketplace/product/%s' % self.other_product.id).status_code, 404)
        pdf = self.url_open('/my/marketplace/order/%s/pdf' % mine.id)
        self.assertEqual(pdf.headers.get('Content-Type'), 'application/pdf')
        self.assertIn('Seller dashboard', self.url_open('/my/home').text)
        self.authenticate('axm_customer', 'axm_customer_pw')
        self.assertIn('Become a seller', self.url_open('/my/home').text)
        self.assertNotIn('/my/marketplace/products', self.url_open('/my/marketplace', allow_redirects=False).text)

    def _axm_csrf(self):
        if callable(getattr(type(self), 'csrf_token', None)):
            return self.csrf_token()  # Odoo 20
        return http.Request.csrf_token(self)

    def test_website_forms(self):
        # review and vote from the shop page
        self.authenticate('axm_customer', 'axm_customer_pw')
        response = self.url_open('/seller/%s/review' % self.seller.axm_shop_slug, data={
            'rating': '4', 'title': 'Nice mugs', 'body': 'Well packed.', 'recommend': 'on',
            'csrf_token': self._axm_csrf()})
        self.assertEqual(response.status_code, 200)
        review = self.env['axm.seller.review'].search([('seller_id', '=', self.seller.id),
                                                        ('author_id', '=', self.customer.id)])
        self.assertEqual((review.rating, review.state, review.recommend), (4, 'published', True))
        self.assertIn('Nice mugs', response.text)
        self.authenticate('axm_seller2', 'axm_seller2_pw')
        self.url_open('/seller/review/%s/vote' % review.id, data={'helpful': '1', 'csrf_token': self._axm_csrf()})
        self.assertEqual(review.helpful_count, 1)
        # a signed-in customer becomes a seller
        self.authenticate('axm_customer', 'axm_customer_pw')
        response = self.url_open('/seller/signup', data={'shop_name': 'Carla Prints', 'phone': '123',
                                                         'description': 'Posters', 'terms': 'on',
                                                         'csrf_token': self._axm_csrf()})
        self.assertEqual(response.status_code, 200)
        self.customer.invalidate_recordset() if hasattr(self.customer, 'invalidate_recordset') else None
        self.assertEqual((self.customer.axm_seller_state, self.customer.axm_shop_name), ('pending', 'Carla Prints'))
        # a visitor signs up: a portal user and a pending seller are created
        self.authenticate(None, None)
        response = self.url_open('/seller/signup', data={'name': 'Dora Visitor', 'email': 'dora@example.com',
                                                         'password': 'long-enough-1', 'confirm_password': 'long-enough-1',
                                                         'shop_name': 'Dora Shop', 'terms': 'on',
                                                         'csrf_token': self._axm_csrf()})
        self.assertEqual(response.status_code, 200)
        user = self.env['res.users'].search([('login', '=', 'dora@example.com')])
        self.assertTrue(user.share)
        self.assertEqual(user.partner_id.axm_seller_state, 'pending')
        # seller product form, ownership of products
        self.authenticate('axm_seller', 'axm_seller_pw1')
        response = self.url_open('/my/marketplace/product/new', data={
            'name': 'Form Cup', 'price': '12.5', 'reference': 'FC-1', 'description': 'From the form',
            'submit': '1', 'csrf_token': self._axm_csrf()})
        self.assertEqual(response.status_code, 200)
        cup = self.env['product.template'].search([('default_code', '=', 'FC-1')])
        self.assertEqual((cup.axm_seller_id, cup.axm_state, cup.list_price), (self.seller, 'pending', 12.5))
        response = self.url_open('/my/marketplace/product/%s' % self.other_product.id, data={
            'name': 'Hijack', 'price': '1', 'csrf_token': self._axm_csrf()})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.other_product.name, 'Oak Board')
