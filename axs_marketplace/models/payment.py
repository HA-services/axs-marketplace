"""Seller payments: requests, approval and payment of the seller balance."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tools import get_param, send_mail

STATES = [('requested', 'New Request'), ('progress', 'In Progress'), ('approved', 'Approved'), ('paid', 'Paid'),
          ('cancel', 'Cancelled')]


class AxmPayment(models.Model):
    _name = 'axm.payment'
    _description = 'Seller Payment'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Reference', required=True, copy=False, readonly=True, default='/')
    seller_id = fields.Many2one('res.partner', 'Seller', required=True, index=True,
                                domain=[('axm_seller_state', '=', 'approved')])
    amount = fields.Monetary(required=True, tracking=True)
    currency_id = fields.Many2one('res.currency', required=True,
                                  default=lambda self: self.env.company.currency_id)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    state = fields.Selection(STATES, default='requested', required=True, tracking=True, index=True)
    request_date = fields.Date('Requested On', default=fields.Date.context_today, readonly=True)
    payment_date = fields.Date('Paid On', copy=False)
    payment_ref = fields.Char('Payment Reference', copy=False, tracking=True)
    note = fields.Text('Note')
    automatic = fields.Boolean('Monthly Request', readonly=True)

    @api.constrains('amount')
    def _check_amount(self):
        if any(payment.amount <= 0 for payment in self):
            raise ValidationError(_('The amount must be positive.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].sudo().next_by_code('axm.payment') or '/'
        return super().create(vals_list)

    @api.model
    def _axm_request(self, seller, amount, note=False):
        """A seller asks for a payment: checked against the minimum and the available balance."""
        amount = round(float(amount or 0), 2)
        minimum = get_param(self.env, 'payment_min')
        available = seller._axm_balances()[seller.id]['available']
        if seller.axm_seller_state != 'approved':
            raise UserError(_('Only approved sellers can request payments.'))
        if amount < minimum:
            raise UserError(_('The minimum payment request is %s.') % minimum)
        if amount > available:
            raise UserError(_('The amount is more than the available balance (%s).') % available)
        payment = self.sudo().create({'seller_id': seller.id, 'amount': amount, 'note': note})
        send_mail(self.env, 'axs_marketplace.mail_payment_status', payment, 'mail_payment')
        return payment

    def _axm_check_officer(self):
        if not self.env.su and not self.env.user.has_group('axs_marketplace.group_officer'):
            raise UserError(_('Only marketplace officers can do this.'))

    def _axm_move(self, state, allowed, extra=None):
        self._axm_check_officer()
        for payment in self:
            if payment.state not in allowed:
                raise UserError(_('%(payment)s cannot move to this status from %(state)s.',
                                  payment=payment.name, state=dict(STATES)[payment.state]))
        self.write(dict(extra or {}, state=state))
        for payment in self:
            send_mail(self.env, 'axs_marketplace.mail_payment_status', payment, 'mail_payment')
        return True

    def action_axm_progress(self):
        return self._axm_move('progress', ['requested'])

    def action_axm_approve(self):
        return self._axm_move('approved', ['requested', 'progress'])

    def action_axm_paid(self):
        return self._axm_move('paid', ['approved'], {'payment_date': fields.Date.context_today(self)})

    def action_axm_cancel(self):
        return self._axm_move('cancel', ['requested', 'progress', 'approved'])

    @api.model
    def _axm_cron_monthly(self):
        """Monthly payment requests for the available balance of every seller, when switched on."""
        if not get_param(self.env, 'auto_payout'):
            return self.browse()
        sellers = self.env['res.partner'].sudo().search([('axm_seller_state', '=', 'approved')])
        minimum = get_param(self.env, 'payment_min')
        created = self.browse()
        for seller_id, values in sellers._axm_balances().items():
            if values['available'] >= minimum and values['available'] > 0:
                created |= self.sudo().create({'seller_id': seller_id, 'amount': values['available'],
                                               'automatic': True, 'note': _('Monthly payment request')})
        return created
