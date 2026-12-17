from odoo import _, api, fields, models
from odoo.exceptions import UserError

TARGETS = {'res.partner': 'action_axm_deny', 'product.template': 'action_axm_reject',
           'axm.stock.request': 'action_axm_reject'}


class AxmRejectWizard(models.TransientModel):
    _name = 'axm.reject.wizard'
    _description = 'Marketplace Rejection'

    res_model = fields.Char(required=True)
    res_ids = fields.Char(required=True)
    applies_to = fields.Char()
    reason_id = fields.Many2one('axm.reject.reason', 'Reason',
                                domain="[('applies_to', 'in', [applies_to, 'all'])]")
    note = fields.Text('Message to the Seller')

    @api.model
    def _axm_open(self, res_model, res_ids, applies_to):
        wizard = self.create({'res_model': res_model, 'res_ids': ','.join(map(str, res_ids)),
                              'applies_to': applies_to})
        return {'type': 'ir.actions.act_window', 'name': _('Reason'), 'res_model': self._name, 'res_id': wizard.id,
                'view_mode': 'form', 'target': 'new'}

    def action_confirm(self):
        self.ensure_one()
        if self.res_model not in TARGETS:
            raise UserError(_('Unknown document.'))
        ids = [int(i) for i in self.res_ids.split(',') if i.isdigit()]
        records = self.env[self.res_model].browse(ids).exists()
        getattr(records, TARGETS[self.res_model])(reason=self.reason_id.id, note=self.note)
        return {'type': 'ir.actions.act_window_close'}
