{
    'name': 'Website Status Checker',
    'version': '1.0',
    'summary': 'Module to check website status',
    'category': 'Tools',
    'author': 'Duy Hung',
    'depends': ['base','os_telegram','mail','contacts_zalo','odoo_integrate_zalo'],
    'data': [
        'security/ir.access.csv',
        'data/cron.xml',
        'data/api_token.xml',
        'views/disk_info.xml',
        'views/http_response.xml',
        'views/loginattempt.xml',
        'views/telegraf_config_views.xml',
        'views/telegraf_data_view.xml',

    ],
    'images': ['check_erro/static/src/img/logo.png'],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
    'assets': {
        'web.assets_backend': [
            'check_erro/static/src/js/copy_to_clipboard_field.js',
            'check_erro/static/src/xml/copy_to_clipboard_field.xml',
        ],
    },
}
