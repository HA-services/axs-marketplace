"""Customer reviews of sellers, with helpful votes."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tools import get_param


class AxmSellerReview(models.Model):
    _name = 'axm.seller.review'
    _description = 'Seller Review'
    _order = 'create_date desc, id desc'

    seller_id = fields.Many2one('res.partner', 'Seller', required=True, index=True, ondelete='cascade')
    author_id = fields.Many2one('res.partner', 'Customer', required=True, ondelete='cascade')
    rating = fields.Integer(required=True, default=5)
    title = fields.Char(required=True)
    body = fields.Text('Review', required=True)
    state = fields.Selection([('pending', 'To Moderate'), ('published', 'Published'), ('hidden', 'Hidden')],
                             default='pending', required=True, index=True)
    recommend = fields.Boolean('Recommends the Seller', default=True)
    vote_ids = fields.One2many('axm.review.vote', 'review_id', 'Votes')
    helpful_count = fields.Integer('Helpful', compute='_compute_votes', store=True)
    unhelpful_count = fields.Integer('Not Helpful', compute='_compute_votes', store=True)

    @api.depends('vote_ids.helpful')
    def _compute_votes(self):
        for review in self:
            review.helpful_count = len(review.vote_ids.filtered('helpful'))
            review.unhelpful_count = len(review.vote_ids) - review.helpful_count

    @api.constrains('rating')
    def _check_rating(self):
        if any(not 1 <= review.rating <= 5 for review in self):
            raise ValidationError(_('The rating must be between 1 and 5.'))

    @api.model
    def _axm_post(self, seller, author, rating, title, body, recommend=True):
        """A customer reviews a seller: one review per customer and seller, not his own shop."""
        if seller.axm_seller_state != 'approved':
            raise UserError(_('This seller cannot be reviewed.'))
        if author.commercial_partner_id == seller.commercial_partner_id:
            raise UserError(_('You cannot review your own shop.'))
        if self.sudo().search_count([('seller_id', '=', seller.id), ('author_id', '=', author.id)]):
            raise UserError(_('You have already reviewed this seller.'))
        title, body = (title or '').strip()[:120], (body or '').strip()[:3000]
        if not title or not body:
            raise UserError(_('Write a title and a review.'))
        state = 'published' if get_param(self.env, 'review_auto_publish') else 'pending'
        return self.sudo().create({'seller_id': seller.id, 'author_id': author.id, 'rating': int(rating),
                                   'title': title, 'body': body, 'recommend': bool(recommend), 'state': state})

    def _axm_vote(self, user, helpful):
        self.ensure_one()
        if self.state != 'published':
            raise UserError(_('This review is not published.'))
        Vote = self.env['axm.review.vote'].sudo()
        vote = Vote.search([('review_id', '=', self.id), ('user_id', '=', user.id)], limit=1)
        if vote:
            vote.helpful = bool(helpful)
        else:
            Vote.create({'review_id': self.id, 'user_id': user.id, 'helpful': bool(helpful)})
        return {'helpful': self.helpful_count, 'unhelpful': self.unhelpful_count}

    def action_axm_publish(self):
        self.write({'state': 'published'})

    def action_axm_hide(self):
        self.write({'state': 'hidden'})


class AxmReviewVote(models.Model):
    _name = 'axm.review.vote'
    _description = 'Seller Review Vote'

    review_id = fields.Many2one('axm.seller.review', required=True, ondelete='cascade', index=True)
    user_id = fields.Many2one('res.users', required=True, ondelete='cascade')
    helpful = fields.Boolean()

    _sql_constraints = [('axm_vote_unique', 'unique(review_id, user_id)', 'One vote per review and user.')]
