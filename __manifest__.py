{
    'name': 'Odoo.sh Sync - Local to Cloud',
    'version': '18.0.1.0.0',
    'category': 'Tools',
    'summary': 'Synchronize data from local Odoo to Odoo.sh (Cloud) with multi-company merge support',
    'author': 'BeitBeirut Development Team',
    'depends': ['base', 'sale', 'purchase', 'stock', 'account'],
    'data': [
        'security/ir.model.access.csv',
        'views/sync_config_views.xml',
        'views/sync_log_views.xml',
        'views/manual_sync_wizard_views.xml',
    ],
    'installable': True,
    'application': False,
    'images': [],
    'license': 'LGPL-3',
}
