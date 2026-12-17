"""Small helpers shared by the marketplace models: settings and version differences."""
from odoo import release

MAJOR = release.version_info[0]

PARAM_PREFIX = 'axs_marketplace.'

DEFAULTS = {
    'seller_user_type': 'portal',
    'auto_approve_seller': False,
    'auto_approve_product': False,
    'auto_approve_stock': False,
    'commission': 10.0,
    'payment_min': 50.0,
    'payment_hold_days': 7,
    'auto_payout': False,
    'low_stock_qty': 5.0,
    'review_auto_publish': True,
    'mail_seller': True,
    'mail_product': True,
    'mail_order': True,
    'mail_stock': True,
    'mail_payment': True,
}


def get_param(env, key):
    """Typed marketplace setting, with its default."""
    params = env['ir.config_parameter'].sudo()
    getter = params.get_param if hasattr(params, 'get_param') else params.get_str
    value = getter(PARAM_PREFIX + key)
    default = DEFAULTS[key]
    if value in (None, False, ''):
        return default
    if isinstance(default, bool):
        return value in ('True', 'true', '1', True)
    if isinstance(default, float):
        try:
            return float(value)
        except ValueError:
            return default
    if isinstance(default, int):
        try:
            return int(float(value))
        except ValueError:
            return default
    return value


def set_param(env, key, value):
    params = env['ir.config_parameter'].sudo()
    setter = params.set_param if hasattr(params, 'set_param') else params.set_str
    setter(PARAM_PREFIX + key, value)


def groups_field(env):
    """Name of the groups field of res.users: renamed in Odoo 19."""
    return 'group_ids' if 'group_ids' in env['res.users']._fields else 'groups_id'


def storable_values():
    """Values that make a product tracked in stock."""
    if MAJOR >= 18:
        return {'type': 'consu', 'is_storable': True}
    return {'detailed_type': 'product'}


def can(record, operation):
    """Access rights check for the current user, without raising."""
    if MAJOR >= 18:
        return record.has_access(operation)
    return record.check_access_rights(operation, raise_exception=False)


def send_mail(env, xmlid, record, setting):
    """Send a marketplace mail template, when the matching notification is switched on."""
    if setting and not get_param(env, setting):
        return False
    template = env.ref(xmlid, raise_if_not_found=False)
    if not template:
        return False
    template.sudo().send_mail(record.id, force_send=False)
    return True


def group_sum(model, domain, groupby, field):
    """{group id: sum of field} in one query, with the read_group API of each version."""
    if MAJOR >= 17:
        rows = model._read_group(domain, [groupby], ['%s:sum' % field])
        return {(key.id if hasattr(key, 'id') else key): value or 0.0 for key, value in rows}
    rows = model.read_group(domain, [groupby, field], [groupby], lazy=False)
    result = {}
    for row in rows:
        key = row[groupby]
        result[key[0] if isinstance(key, (list, tuple)) else key] = row[field] or 0.0
    return result


def group_count(model, domain, groupby):
    """{group id: count} in one query."""
    if MAJOR >= 17:
        rows = model._read_group(domain, [groupby], ['__count'])
        return {(key.id if hasattr(key, 'id') else key): value for key, value in rows}
    rows = model.read_group(domain, [groupby], [groupby], lazy=False)
    result = {}
    for row in rows:
        key = row[groupby]
        result[key[0] if isinstance(key, (list, tuple)) else key] = row['__count']
    return result
