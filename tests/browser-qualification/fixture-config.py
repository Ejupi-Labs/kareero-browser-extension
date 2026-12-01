#!/usr/bin/env python3
"""Pure renderer for a fresh scope's stock Odoo configuration.

The caller owns exclusive creation, secret custody, mount identity and cleanup.
This module intentionally prints nothing and performs no filesystem operation.
"""
import re

PASSWORD = re.compile(r'[A-Za-z0-9_-]{43}\Z')


def render(password):
    if not isinstance(password, str) or not PASSWORD.fullmatch(password):
        raise ValueError('INVALID_SCOPE_SECRET')
    return ('[options]\n'
            'addons_path = /mnt/extra-addons\n'
            'data_dir = /var/lib/odoo\n'
            'db_host = db\n'
            'db_port = 5432\n'
            'db_user = listing_fixture_app\n'
            f'db_password = {password}\n'
            'db_name = listing_fixture\n'
            'dbfilter = ^listing_fixture$\n'
            'list_db = False\n'
            'proxy_mode = True\n'
            'max_cron_threads = 0\n'
            'workers = 0\n')
