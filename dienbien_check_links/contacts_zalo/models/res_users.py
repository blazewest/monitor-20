from odoo import models, fields, api

class ResUsers(models.Model):
    _inherit = 'res.partner'

    id_zalo = fields.Char(string='Zalo ID')
    has_document_active_contract = fields.Boolean(
        string='Có hợp đồng TD đang hiệu lực',
        compute='_compute_has_active_contract'
    )

    has_web_active_contract = fields.Boolean(
        string='Có hợp đồng WEB đang hiệu lực',
        compute='_compute_has_active_contract'
    )

    def _compute_has_active_contract(self):
        Contract = self.env['contract.management']

        for partner in self:
            count_document = Contract.search_count([
                ('partner_a_id', '=', partner.id),
                ('state', '=', 'active'),
                ('service_content', '=', 'document')
            ])

            count_web = Contract.search_count([
                ('partner_a_id', '=', partner.id),
                ('state', '=', 'active'),
                ('service_content', '=', 'web')
            ])

            partner.has_document_active_contract = bool(count_document)
            partner.has_web_active_contract = bool(count_web)