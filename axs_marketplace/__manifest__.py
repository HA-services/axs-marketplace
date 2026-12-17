{
    'name': 'AXSync Multi-Vendor Marketplace',
    'version': '16.0.1.0.0',
    'summary': 'Turn your Odoo website into a multi-vendor marketplace: seller sign-up and approval, product and '
               'stock approval, seller orders, commission, seller payments, dashboard, seller shops and reviews, '
               'website seller dashboard and bulk upload',
    'description': 'Multi-vendor marketplace by AXSync.',
    'category': 'Website/eCommerce',
    'author': 'AXSync',
    'website': 'https://axsync.com',
    'support': 'hunain@axsync.com',
    'license': 'OPL-1',
    'price': 125.0,
    'currency': 'USD',
    'depends': ['website_sale', 'sale_management', 'stock', 'mail', 'portal'],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'security/rules.xml',
        'data/data.xml',
        'data/mail_templates.xml',
        'views/seller_views.xml',
        'views/product_views.xml',
        'views/order_views.xml',
        'views/other_views.xml',
        'views/settings_views.xml',
        'views/website_templates.xml',
        'report/sub_order_report.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'axs_marketplace/static/src/scss/dashboard.scss',
            'axs_marketplace/static/src/js/dashboard.js',
            'axs_marketplace/static/src/xml/dashboard.xml',
        ],
        'web.assets_frontend': [
            'axs_marketplace/static/src/scss/website.scss',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': True,
}
