# -*- coding: utf-8 -*-
{
    "name": "Gold Buying & Loans",
    "summary": "Buy old gold, melt it, sell the bars and see the profit of every deal",
    "description": """
Gold Buying & Loans
===================
For shops that buy old gold, pawn shops and gold lenders: enquiries, ID checks, appraisal with photos, offers, payments, melting,
bar assays, bar sales, profit for each deal, incentives and gold loans. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "19.0.1.0.0",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-gold-buying",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "product", "account"],
    "data": [
        "security/gold_groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/gold_data.xml",
        "report/gold_reports.xml",
        "views/gold_setup_views.xml",
        "views/gold_customer_views.xml",
        "views/gold_item_views.xml",
        "views/gold_deal_views.xml",
        "views/gold_lot_views.xml",
        "views/gold_sale_views.xml",
        "views/gold_loan_views.xml",
        "views/gold_incentive_views.xml",
        "views/gold_board_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "demo": ["demo/gold_demo.xml"],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
