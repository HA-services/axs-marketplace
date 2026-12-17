"""Bulk upload of seller products (CSV, or ZIP with images) and stock quantities (CSV)."""
import base64
import csv
import io
import zipfile

from odoo import _, fields, models
from odoo.exceptions import UserError

from .tools import storable_values

MAX_ROWS = 1000
PRODUCT_COLUMNS = ['name', 'price', 'description', 'category', 'quantity', 'reference', 'image']
STOCK_COLUMNS = ['reference', 'name', 'quantity']


class AxmUpload(models.Model):
    _name = 'axm.upload'
    _description = 'Marketplace Bulk Upload'
    _order = 'id desc'

    seller_id = fields.Many2one('res.partner', 'Seller', required=True, index=True)
    upload_type = fields.Selection([('product', 'Products'), ('stock', 'Stock quantities')], required=True)
    filename = fields.Char()
    created_count = fields.Integer('Created')
    error_count = fields.Integer('Lines with Errors')
    errors = fields.Text('Error Details')
    create_date = fields.Datetime('Uploaded On', readonly=True)

    def _axm_rows(self, content, filename):
        """Rows of a CSV file, or of the CSV file of a ZIP archive, with the archive's files by name."""
        files = {}
        if filename.lower().endswith('.zip'):
            try:
                archive = zipfile.ZipFile(io.BytesIO(content))
            except zipfile.BadZipFile:
                raise UserError(_('This ZIP file cannot be read.'))
            names = [n for n in archive.namelist() if not n.endswith('/')]
            csv_names = [n for n in names if n.lower().endswith('.csv')]
            if not csv_names:
                raise UserError(_('The ZIP file must contain a CSV file.'))
            for name in names:
                info = archive.getinfo(name)
                if info.file_size > 5 * 1024 * 1024:
                    continue
                files[name.rsplit('/', 1)[-1].lower()] = archive.read(name)
            content = archive.read(csv_names[0])
        try:
            text = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = content.decode('latin-1')
        reader = csv.DictReader(io.StringIO(text))
        rows = []
        for index, row in enumerate(reader):
            if index >= MAX_ROWS:
                raise UserError(_('A file can hold at most %s rows.') % MAX_ROWS)
            rows.append({(k or '').strip().lower(): (v or '').strip() for k, v in row.items()})
        return rows, files

    def _axm_import(self, seller, upload_type, content, filename):
        """Create the seller's products or stock requests from a file; every row is checked on its own."""
        if seller.axm_seller_state != 'approved':
            raise UserError(_('Only approved sellers can upload files.'))
        rows, files = self._axm_rows(content, filename or '')
        errors, created = [], 0
        Product = self.env['product.template'].sudo()
        Request = self.env['axm.stock.request'].sudo()
        Category = self.env['product.public.category'].sudo()
        for line, row in enumerate(rows, start=2):
            try:
                with self.env.cr.savepoint():
                    if upload_type == 'product':
                        created += self._axm_import_product(seller, row, files, Product, Request, Category)
                    else:
                        created += self._axm_import_stock(seller, row, Product, Request)
            except (UserError, ValueError) as error:
                errors.append(_('Line %(line)s: %(error)s', line=line, error=getattr(error, 'args', [error])[0]))
        return self.sudo().create({'seller_id': seller.id, 'upload_type': upload_type, 'filename': filename,
                                   'created_count': created, 'error_count': len(errors),
                                   'errors': '\n'.join(errors) or False})

    def _axm_import_product(self, seller, row, files, Product, Request, Category):
        name = row.get('name')
        if not name:
            raise UserError(_('the name is missing'))
        try:
            price = float((row.get('price') or '0').replace(',', '.'))
            quantity = float((row.get('quantity') or '0').replace(',', '.'))
        except ValueError:
            raise UserError(_('price and quantity must be numbers'))
        if price < 0 or quantity < 0:
            raise UserError(_('price and quantity cannot be negative'))
        values = dict(storable_values(), name=name[:200], list_price=price, axm_seller_id=seller.id,
                      axm_state='draft', description_sale=row.get('description') or False,
                      default_code=row.get('reference') or False, sale_ok=True)
        if row.get('category'):
            category = Category.search([('name', '=ilike', row['category'])], limit=1)
            if category:
                values['public_categ_ids'] = [(6, 0, category.ids)]
        image = row.get('image', '').lower()
        if image:
            if image not in files:
                raise UserError(_('image %s is not in the ZIP file') % row['image'])
            values['image_1920'] = base64.b64encode(files[image]).decode()
        product = Product.create(values)
        product.action_axm_submit()
        if quantity:
            Request.create({'seller_id': seller.id, 'product_tmpl_id': product.id,
                            'quantity': quantity}).action_axm_request()
        return 1

    def _axm_import_stock(self, seller, row, Product, Request):
        key, value = ('default_code', row['reference']) if row.get('reference') else ('name', row.get('name'))
        if not value:
            raise UserError(_('give the product reference or name'))
        product = Product.search([('axm_seller_id', '=', seller.id), (key, '=', value)], limit=1)
        if not product:
            raise UserError(_('no product of yours named %s') % value)
        try:
            quantity = float((row.get('quantity') or '').replace(',', '.'))
        except ValueError:
            raise UserError(_('the quantity must be a number'))
        if quantity <= 0:
            raise UserError(_('the quantity must be positive'))
        Request.create({'seller_id': seller.id, 'product_tmpl_id': product.id,
                        'quantity': quantity}).action_axm_request()
        return 1
