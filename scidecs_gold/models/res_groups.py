# -*- coding: utf-8 -*-
from odoo import api, models


class ResGroups(models.Model):
    _inherit = "res.groups"

    @api.model
    def _gold_setup_groups(self):
        """Show the four gold groups as one drop-down on the user form.

        Odoo 17 and 18 group them by application category, Odoo 19 and 20 by privilege.
        """
        groups = self.browse()
        for name in ("front", "appraiser", "vault", "manager"):
            groups |= self.env.ref("scidecs_gold.group_gold_%s" % name)
        category = self.env.ref("scidecs_gold.module_category_gold")
        if "privilege_id" not in self._fields:
            groups.write({"category_id": category.id})
            return
        privilege = self.env.ref("scidecs_gold.privilege_gold", raise_if_not_found=False)
        if not privilege:
            privilege = self.env["res.groups.privilege"].create({"name": "Gold Buying", "category_id": category.id})
            self.env["ir.model.data"].create({
                "module": "scidecs_gold", "name": "privilege_gold", "model": "res.groups.privilege",
                "res_id": privilege.id, "noupdate": True})
        groups.write({"privilege_id": privilege.id})
