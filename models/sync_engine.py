from xmlrpc import client

from odoo import fields, models

import logging

_logger = logging.getLogger(__name__)


class OdooShSyncEngine(models.AbstractModel):
    _name = 'odoo.sh.sync.engine'
    _description = 'Odoo.sh Sync Engine'

    _SUPPORTED_MODELS = {
        'res.company',
        'res.partner',
        'product.category',
        'product.template',
        'product.product',
        'sale.order',
        'sale.order.line',
        'purchase.order',
        'purchase.order.line',
        'stock.picking',
        'stock.move',
        'stock.move.line',
        'account.move',
        'account.move.line',
        'account.payment',
        'pos.order',
        'pos.order.line',
        'pos.payment',
    }

    def execute_sync(self, config_id):
        log = False
        lock_key = False
        try:
            config = self.env['odoo.sh.sync.config'].browse(config_id)
            if not config.active:
                return False

            lock_key = self._sync_lock_key(config.id)
            if not self._try_acquire_sync_lock(lock_key):
                self.env.cr.rollback()
                self.env['odoo.sh.sync.log'].create({
                    'name': f"{config.name} - {fields.Datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                    'config_id': config.id,
                    'sync_start': fields.Datetime.now(),
                    'sync_end': fields.Datetime.now(),
                    'status': 'error',
                    'error_log': 'Another sync is already running for this configuration.',
                })
                self.env.cr.commit()
                return False

            sync_start = fields.Datetime.now()
            log = self.env['odoo.sh.sync.log'].create({
                'name': f"{config.name} - {sync_start.strftime('%Y-%m-%d %H:%M:%S')}",
                'config_id': config.id,
                'sync_start': sync_start,
                'status': 'pending',
            })
            self.env.cr.commit()

            uid, object_proxy = self._get_remote_client(config)
            company_map = {}
            category_map = {}
            template_map = {}
            total = 0
            success = 0
            errors = 0
            details = []
            error_lines = []

            models_to_sync = [m.strip() for m in config.sync_models.split('\n') if m.strip()]
            for model_name in self._order_models(models_to_sync):
                try:
                    records = self._get_changed_records(config, model_name)
                    total += len(records)

                    if model_name not in self._SUPPORTED_MODELS:
                        raise ValueError(
                            f"Model '{model_name}' is not supported yet. "
                            "Supported models: res.company, res.partner, "
                            "product.category, product.template, product.product, "
                            "sales, purchases, inventory, accounting, and POS transactions."
                        )

                    model_success = 0
                    model_errors = 0
                    for record in records:
                        try:
                            if model_name == 'res.company':
                                remote_id = self._sync_company(config, record, uid, object_proxy)
                                company_map[record.id] = remote_id
                            elif model_name == 'res.partner':
                                self._sync_partner(config, record, uid, object_proxy, company_map)
                            elif model_name == 'product.category':
                                remote_id = self._sync_product_category(
                                    config, record, uid, object_proxy, category_map
                                )
                                category_map[record.id] = remote_id
                            elif model_name == 'product.template':
                                remote_id = self._sync_product_template(
                                    config, record, uid, object_proxy, company_map, category_map, template_map
                                )
                                template_map[record.id] = remote_id
                            elif model_name == 'product.product':
                                self._sync_product_variant(
                                    config, record, uid, object_proxy, company_map, category_map, template_map
                                )
                            elif model_name == 'sale.order':
                                self._sync_sale_order(config, record, uid, object_proxy, company_map)
                            elif model_name == 'sale.order.line':
                                self._sync_sale_order_line(config, record, uid, object_proxy, company_map, category_map, template_map)
                            elif model_name == 'purchase.order':
                                self._sync_purchase_order(config, record, uid, object_proxy, company_map)
                            elif model_name == 'purchase.order.line':
                                self._sync_purchase_order_line(config, record, uid, object_proxy, company_map, category_map, template_map)
                            elif model_name == 'stock.picking':
                                self._sync_stock_picking(config, record, uid, object_proxy, company_map)
                            elif model_name == 'stock.move':
                                self._sync_stock_move(config, record, uid, object_proxy, company_map, category_map, template_map)
                            elif model_name == 'stock.move.line':
                                self._sync_stock_move_line(config, record, uid, object_proxy, company_map, category_map, template_map)
                            elif model_name == 'account.move':
                                self._sync_account_move(config, record, uid, object_proxy, company_map)
                            elif model_name == 'account.move.line':
                                self._sync_account_move_line(config, record, uid, object_proxy, company_map, category_map, template_map)
                            elif model_name == 'account.payment':
                                self._sync_account_payment(config, record, uid, object_proxy, company_map)
                            elif model_name == 'pos.order':
                                self._sync_pos_order(config, record, uid, object_proxy, company_map)
                            elif model_name == 'pos.order.line':
                                self._sync_pos_order_line(config, record, uid, object_proxy, company_map, category_map, template_map)
                            elif model_name == 'pos.payment':
                                self._sync_pos_payment(config, record, uid, object_proxy, company_map)
                            model_success += 1
                            success += 1
                        except Exception as record_error:
                            model_errors += 1
                            errors += 1
                            error_lines.append(
                                f"{model_name} {record.id} ({record.display_name}): {record_error}"
                            )
                            _logger.exception("Error syncing %s record %s", model_name, record.id)

                    details.append(
                        f"{model_name}: found={len(records)} synced={model_success} errors={model_errors}"
                    )
                except Exception as model_error:
                    errors += 1
                    error_lines.append(f"{model_name}: {model_error}")
                    _logger.exception("Error syncing model %s", model_name)

                log.write({
                    'status': 'pending',
                    'total_records': total,
                    'success_records': success,
                    'error_records': errors,
                    'sync_details': "\n".join(details) if details else "No models were processed.",
                    'error_log': "\n".join(error_lines) if error_lines else False,
                })
                self.env.cr.commit()

            config.write({'last_sync_date': sync_start})
            log.write({
                'status': 'success' if errors == 0 else ('partial' if success else 'error'),
                'sync_end': fields.Datetime.now(),
                'total_records': total,
                'success_records': success,
                'error_records': errors,
                'sync_details': "\n".join(details) if details else "No models were processed.",
                'error_log': "\n".join(error_lines) if error_lines else False,
            })
            self.env.cr.commit()
            return True
        except Exception as sync_error:
            _logger.exception("Sync error: %s", sync_error)
            self.env.cr.rollback()
            if log:
                log = self.env['odoo.sh.sync.log'].browse(log.id)
                log.write({
                    'status': 'error',
                    'sync_end': fields.Datetime.now(),
                    'error_log': str(sync_error),
                })
                self.env.cr.commit()
            return False
        finally:
            if lock_key:
                try:
                    self._release_sync_lock(lock_key)
                except Exception:
                    _logger.exception("Failed to release sync lock for config %s", config_id)

    def _get_changed_records(self, config, model_name):
        if model_name not in self.env:
            return []
        model_class = self.env[model_name]

        domain = []
        if config.last_sync_date:
            domain.append(('write_date', '>', config.last_sync_date))

        if config.local_company_ids:
            company_ids = config.local_company_ids.ids
            if model_name == 'res.company':
                domain.append(('id', 'in', company_ids))
            elif 'company_id' in model_class._fields:
                # Shared contacts often have no company_id in Odoo. Include them as well.
                domain = ['|', ('company_id', '=', False), ('company_id', 'in', company_ids)] + domain

        records = model_class.search(domain)
        if model_name == 'res.partner':
            company_partner_ids = config.local_company_ids.mapped('partner_id').ids
            if company_partner_ids:
                records = records.filtered(lambda record: record.id not in company_partner_ids)
            records = records.sorted(key=lambda record: (1 if record.parent_id else 0, record.id))
        elif model_name == 'product.category':
            records = records.sorted(key=lambda record: (self._record_depth(record, 'parent_id'), record.id))
        elif model_name == 'product.template':
            records = records.sorted(key=lambda record: record.id)
        elif model_name == 'product.product':
            records = records.sorted(key=lambda record: (record.product_tmpl_id.id, record.id))
        elif model_name == 'account.move.line':
            records = records.filtered(
                lambda line: line.move_id.move_type == 'entry' or line in line.move_id.invoice_line_ids
            )
        return records

    def _order_models(self, models_to_sync):
        ordered = []
        for model_name in (
            'res.company',
            'res.partner',
            'product.category',
            'product.template',
            'product.product',
            'sale.order',
            'sale.order.line',
            'purchase.order',
            'purchase.order.line',
            'stock.picking',
            'stock.move',
            'stock.move.line',
            'account.move',
            'account.move.line',
            'account.payment',
            'pos.order',
            'pos.order.line',
            'pos.payment',
        ):
            if model_name in models_to_sync:
                ordered.append(model_name)
        for model_name in models_to_sync:
            if model_name not in ordered:
                ordered.append(model_name)
        return ordered

    def _record_depth(self, record, parent_field):
        depth = 0
        parent = record[parent_field]
        while parent:
            depth += 1
            parent = parent[parent_field]
        return depth

    def _get_remote_client(self, config):
        url = config.odoo_sh_url.rstrip('/')
        common = client.ServerProxy(f'{url}/xmlrpc/2/common', allow_none=True)
        uid = common.authenticate(
            config.odoo_sh_database,
            config.odoo_sh_username,
            config.odoo_sh_password,
            {},
        )
        if not uid:
            raise ValueError("Authentication failed. Check remote URL, database, username, and password.")

        object_proxy = client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
        return uid, object_proxy

    def _sync_lock_key(self, config_id):
        return 880000 + int(config_id)

    def _try_acquire_sync_lock(self, lock_key):
        self.env.cr.execute("SELECT pg_try_advisory_lock(%s)", (lock_key,))
        row = self.env.cr.fetchone()
        return bool(row and row[0])

    def _release_sync_lock(self, lock_key):
        self.env.cr.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))

    def _execute_kw(self, object_proxy, config, uid, model, method, args=None, kwargs=None):
        return object_proxy.execute_kw(
            config.odoo_sh_database,
            uid,
            config.odoo_sh_password,
            model,
            method,
            args or [],
            kwargs or {},
        )

    def _mapped_remote_id(self, config, model_name, local_id):
        if 'odoo.sh.sync.map' not in self.env:
            return False
        mapped = self.env['odoo.sh.sync.map'].search([
            ('config_id', '=', config.id),
            ('model_name', '=', model_name),
            ('local_res_id', '=', local_id),
        ], limit=1)
        return mapped.remote_res_id if mapped else False

    def _remember_mapping(self, config, model_name, record, remote_id):
        if not remote_id or 'odoo.sh.sync.map' not in self.env:
            return remote_id
        values = {
            'config_id': config.id,
            'model_name': model_name,
            'local_res_id': record.id,
            'remote_res_id': remote_id,
            'last_write_date': record.write_date,
        }
        mapped = self.env['odoo.sh.sync.map'].search([
            ('config_id', '=', config.id),
            ('model_name', '=', model_name),
            ('local_res_id', '=', record.id),
        ], limit=1)
        if mapped:
            mapped.write(values)
        else:
            self.env['odoo.sh.sync.map'].create(values)
        return remote_id

    def _remote_search(self, object_proxy, config, uid, model_name, domain, limit=1):
        ids = self._execute_kw(
            object_proxy,
            config,
            uid,
            model_name,
            'search',
            [domain],
            {'limit': limit},
        )
        return ids[0] if ids else False

    def _create_or_update_remote(self, config, record, uid, object_proxy, model_name, values, domain):
        remote_id = self._mapped_remote_id(config, model_name, record.id)
        if not remote_id and domain:
            remote_id = self._remote_search(object_proxy, config, uid, model_name, domain)
        if remote_id:
            self._execute_kw(object_proxy, config, uid, model_name, 'write', [[remote_id], values])
        else:
            remote_id = self._execute_kw(object_proxy, config, uid, model_name, 'create', [values])
        return self._remember_mapping(config, model_name, record, remote_id)

    def _sync_company(self, config, company, uid, object_proxy):
        values = self._prepare_company_values(config, company, uid, object_proxy)
        remote_id = self._find_remote_company_id(config, company, uid, object_proxy)
        if remote_id:
            self._execute_kw(object_proxy, config, uid, 'res.company', 'write', [[remote_id], values])
        else:
            remote_id = self._execute_kw(object_proxy, config, uid, 'res.company', 'create', [values])
        return self._remember_mapping(config, 'res.company', company, remote_id)

    def _sync_partner(self, config, partner, uid, object_proxy, company_map):
        values = self._prepare_partner_values(config, partner, uid, object_proxy, company_map)
        remote_company_id = values.get('company_id')
        remote_parent_id = values.get('parent_id')
        remote_id = self._find_remote_partner_id(
            config, partner, uid, object_proxy, remote_company_id, remote_parent_id
        )
        if remote_id:
            self._execute_kw(object_proxy, config, uid, 'res.partner', 'write', [[remote_id], values])
        else:
            remote_id = self._execute_kw(object_proxy, config, uid, 'res.partner', 'create', [values])
        return self._remember_mapping(config, 'res.partner', partner, remote_id)

    def _sync_product_category(self, config, category, uid, object_proxy, category_map):
        values = self._prepare_product_category_values(config, category, uid, object_proxy, category_map)
        remote_parent_id = values.get('parent_id')
        remote_id = self._find_remote_product_category_id(
            config, category, uid, object_proxy, remote_parent_id
        )
        if remote_id:
            self._execute_kw(object_proxy, config, uid, 'product.category', 'write', [[remote_id], values])
        else:
            remote_id = self._execute_kw(object_proxy, config, uid, 'product.category', 'create', [values])
        return self._remember_mapping(config, 'product.category', category, remote_id)

    def _sync_product_template(
        self, config, template, uid, object_proxy, company_map, category_map, template_map
    ):
        values = self._prepare_product_template_values(
            config, template, uid, object_proxy, company_map, category_map
        )
        remote_company_id = values.get('company_id')
        remote_id = self._find_remote_product_template_id(
            config, template, uid, object_proxy, remote_company_id
        )
        if remote_id:
            self._execute_kw(object_proxy, config, uid, 'product.template', 'write', [[remote_id], values])
        else:
            remote_id = self._execute_kw(object_proxy, config, uid, 'product.template', 'create', [values])
        return self._remember_mapping(config, 'product.template', template, remote_id)

    def _sync_product_variant(
        self, config, product, uid, object_proxy, company_map, category_map, template_map
    ):
        remote_template_id = template_map.get(product.product_tmpl_id.id)
        if not remote_template_id:
            remote_template_id = self._sync_product_template(
                config,
                product.product_tmpl_id,
                uid,
                object_proxy,
                company_map,
                category_map,
                template_map,
            )
            template_map[product.product_tmpl_id.id] = remote_template_id

        values = self._prepare_product_variant_values(product)
        remote_id = self._find_remote_product_variant_id(
            config, product, uid, object_proxy, remote_template_id
        )
        if remote_id:
            self._execute_kw(object_proxy, config, uid, 'product.product', 'write', [[remote_id], values])
        else:
            values['product_tmpl_id'] = remote_template_id
            remote_id = self._execute_kw(object_proxy, config, uid, 'product.product', 'create', [values])
        return self._remember_mapping(config, 'product.product', product, remote_id)

    def _sync_sale_order(self, config, order, uid, object_proxy, company_map):
        values = self._prepare_sale_order_values(config, order, uid, object_proxy, company_map)
        return self._create_or_update_remote(
            config, order, uid, object_proxy, 'sale.order', values, [('name', '=', order.name)]
        )

    def _sync_sale_order_line(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = self._prepare_sale_order_line_values(
            config, line, uid, object_proxy, company_map, category_map, template_map
        )
        domain = [('order_id', '=', values['order_id']), ('name', '=', values.get('name') or line.name)]
        if values.get('product_id'):
            domain.append(('product_id', '=', values['product_id']))
        return self._create_or_update_remote(config, line, uid, object_proxy, 'sale.order.line', values, domain)

    def _sync_purchase_order(self, config, order, uid, object_proxy, company_map):
        values = self._prepare_purchase_order_values(config, order, uid, object_proxy, company_map)
        return self._create_or_update_remote(
            config, order, uid, object_proxy, 'purchase.order', values, [('name', '=', order.name)]
        )

    def _sync_purchase_order_line(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = self._prepare_purchase_order_line_values(
            config, line, uid, object_proxy, company_map, category_map, template_map
        )
        domain = [('order_id', '=', values['order_id']), ('name', '=', values.get('name') or line.name)]
        if values.get('product_id'):
            domain.append(('product_id', '=', values['product_id']))
        return self._create_or_update_remote(config, line, uid, object_proxy, 'purchase.order.line', values, domain)

    def _sync_stock_picking(self, config, picking, uid, object_proxy, company_map):
        values = self._prepare_stock_picking_values(config, picking, uid, object_proxy, company_map)
        return self._create_or_update_remote(
            config, picking, uid, object_proxy, 'stock.picking', values, [('name', '=', picking.name)]
        )

    def _sync_stock_move(self, config, move, uid, object_proxy, company_map, category_map, template_map):
        values = self._prepare_stock_move_values(
            config, move, uid, object_proxy, company_map, category_map, template_map
        )
        domain = [('name', '=', move.name)]
        if values.get('picking_id'):
            domain.append(('picking_id', '=', values['picking_id']))
        if values.get('product_id'):
            domain.append(('product_id', '=', values['product_id']))
        return self._create_or_update_remote(config, move, uid, object_proxy, 'stock.move', values, domain)

    def _sync_stock_move_line(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = self._prepare_stock_move_line_values(
            config, line, uid, object_proxy, company_map, category_map, template_map
        )
        domain = []
        if values.get('move_id'):
            domain.append(('move_id', '=', values['move_id']))
        if values.get('product_id'):
            domain.append(('product_id', '=', values['product_id']))
        return self._create_or_update_remote(config, line, uid, object_proxy, 'stock.move.line', values, domain)

    def _sync_account_move(self, config, move, uid, object_proxy, company_map):
        values = self._prepare_account_move_values(config, move, uid, object_proxy, company_map)
        domain = [('name', '=', move.name)] if move.name and move.name != '/' else [('ref', '=', move.ref or move.name)]
        return self._create_or_update_remote(config, move, uid, object_proxy, 'account.move', values, domain)

    def _sync_account_move_line(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = self._prepare_account_move_line_values(
            config, line, uid, object_proxy, company_map, category_map, template_map
        )
        domain = [('move_id', '=', values['move_id']), ('name', '=', values.get('name') or line.name or '/')]
        if values.get('account_id'):
            domain.append(('account_id', '=', values['account_id']))
        return self._create_or_update_remote(config, line, uid, object_proxy, 'account.move.line', values, domain)

    def _sync_account_payment(self, config, payment, uid, object_proxy, company_map):
        values = self._prepare_account_payment_values(config, payment, uid, object_proxy, company_map)
        if payment.name and payment.name != '/':
            domain = [('name', '=', payment.name)]
        elif 'memo' in payment._fields and payment.memo:
            domain = [('memo', '=', payment.memo)]
        else:
            domain = []
        return self._create_or_update_remote(config, payment, uid, object_proxy, 'account.payment', values, domain)

    def _sync_pos_order(self, config, order, uid, object_proxy, company_map):
        values = self._prepare_pos_order_values(config, order, uid, object_proxy, company_map)
        return self._create_or_update_remote(
            config, order, uid, object_proxy, 'pos.order', values, [('name', '=', order.name)]
        )

    def _sync_pos_order_line(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = self._prepare_pos_order_line_values(
            config, line, uid, object_proxy, company_map, category_map, template_map
        )
        return self._create_or_update_remote(
            config,
            line,
            uid,
            object_proxy,
            'pos.order.line',
            values,
            [('order_id', '=', values['order_id']), ('full_product_name', '=', values.get('full_product_name'))],
        )

    def _sync_pos_payment(self, config, payment, uid, object_proxy, company_map):
        values = self._prepare_pos_payment_values(config, payment, uid, object_proxy, company_map)
        return self._create_or_update_remote(
            config,
            payment,
            uid,
            object_proxy,
            'pos.payment',
            values,
            [('pos_order_id', '=', values['pos_order_id']), ('amount', '=', values.get('amount') or 0.0)],
        )

    def _prepare_company_values(self, config, company, uid, object_proxy):
        values = {'name': company.name}
        for field_name in ('phone', 'email', 'website', 'vat'):
            if field_name in company._fields and company[field_name]:
                if field_name == 'vat' and company[field_name] == '/':
                    continue
                values[field_name] = self._xmlrpc_value(company[field_name])

        remote_country_id = self._find_remote_country_id(config, company.country_id, uid, object_proxy)
        if remote_country_id:
            values['country_id'] = remote_country_id
        return values

    def _prepare_partner_values(self, config, partner, uid, object_proxy, company_map):
        values = {
            'name': partner.name or partner.display_name or '/',
            'company_type': self._xmlrpc_value(partner.company_type or 'person'),
            'is_company': bool(partner.is_company),
            'active': bool(partner.active),
        }
        for field_name in (
            'email', 'phone', 'mobile', 'street', 'street2', 'zip', 'city',
            'function', 'website', 'comment', 'vat',
        ):
            if field_name in partner._fields and partner[field_name]:
                if field_name == 'vat' and partner[field_name] == '/':
                    continue
                values[field_name] = self._xmlrpc_value(partner[field_name])

        if partner.company_id:
            remote_company_id = company_map.get(partner.company_id.id)
            if not remote_company_id:
                remote_company_id = self._find_remote_company_id(config, partner.company_id, uid, object_proxy)
                if not remote_company_id:
                    remote_company_id = self._sync_company(config, partner.company_id, uid, object_proxy)
                company_map[partner.company_id.id] = remote_company_id
            values['company_id'] = remote_company_id

        if partner.parent_id:
            remote_parent_id = self._find_remote_parent_partner_id(
                config, partner.parent_id, uid, object_proxy, company_map
            )
            if remote_parent_id:
                values['parent_id'] = remote_parent_id

        remote_country_id = self._find_remote_country_id(config, partner.country_id, uid, object_proxy)
        if remote_country_id:
            values['country_id'] = remote_country_id

        remote_state_id = self._find_remote_state_id(
            config,
            partner.state_id,
            remote_country_id,
            uid,
            object_proxy,
        )
        if remote_state_id:
            values['state_id'] = remote_state_id

        if 'user_id' in partner._fields and partner.user_id:
            values['user_id'] = self._remote_user_id(config, partner.user_id, uid, object_proxy)

        return values

    def _prepare_product_category_values(self, config, category, uid, object_proxy, category_map):
        values = {'name': category.name}
        if 'parent_id' in category._fields and category.parent_id:
            remote_parent_id = category_map.get(category.parent_id.id)
            if not remote_parent_id:
                remote_parent_id = self._find_remote_product_category_id(
                    config, category.parent_id, uid, object_proxy, False
                )
                if not remote_parent_id:
                    remote_parent_id = self._sync_product_category(
                        config, category.parent_id, uid, object_proxy, category_map
                    )
                category_map[category.parent_id.id] = remote_parent_id
            values['parent_id'] = remote_parent_id
        return values

    def _prepare_product_template_values(self, config, template, uid, object_proxy, company_map, category_map):
        values = {
            'name': template.name or template.display_name or '/',
            'active': bool(template.active),
        }

        for field_name in ('sale_ok', 'purchase_ok', 'can_be_expensed'):
            if field_name in template._fields:
                values[field_name] = bool(template[field_name])

        for field_name in (
            'default_code', 'barcode', 'list_price', 'standard_price', 'weight', 'volume',
            'description', 'description_sale', 'description_purchase', 'invoice_policy', 'tracking',
        ):
            if field_name in template._fields and template[field_name]:
                values[field_name] = self._xmlrpc_value(template[field_name])

        for field_name in ('detailed_type', 'type'):
            if field_name in template._fields and template[field_name]:
                values[field_name] = self._xmlrpc_value(template[field_name])

        if 'categ_id' in template._fields and template.categ_id:
            remote_category_id = category_map.get(template.categ_id.id)
            if not remote_category_id:
                remote_category_id = self._find_remote_product_category_id(
                    config, template.categ_id, uid, object_proxy, False
                )
                if not remote_category_id:
                    remote_category_id = self._sync_product_category(
                        config, template.categ_id, uid, object_proxy, category_map
                    )
                category_map[template.categ_id.id] = remote_category_id
            values['categ_id'] = remote_category_id

        if 'company_id' in template._fields and template.company_id:
            remote_company_id = company_map.get(template.company_id.id)
            if not remote_company_id:
                remote_company_id = self._find_remote_company_id(config, template.company_id, uid, object_proxy)
                if not remote_company_id:
                    remote_company_id = self._sync_company(config, template.company_id, uid, object_proxy)
                company_map[template.company_id.id] = remote_company_id
            values['company_id'] = remote_company_id

        remote_uom_id = self._find_remote_uom_id(config, template.uom_id, uid, object_proxy)
        if remote_uom_id:
            values['uom_id'] = remote_uom_id

        remote_purchase_uom_id = self._find_remote_uom_id(config, template.uom_po_id, uid, object_proxy)
        if remote_purchase_uom_id:
            values['uom_po_id'] = remote_purchase_uom_id

        return values

    def _prepare_product_variant_values(self, product):
        values = {'active': bool(product.active)}
        for field_name in ('default_code', 'barcode', 'weight', 'volume'):
            if field_name in product._fields and product[field_name]:
                values[field_name] = self._xmlrpc_value(product[field_name])
        return values

    def _prepare_sale_order_values(self, config, order, uid, object_proxy, company_map):
        values = {
            'partner_id': self._remote_partner_id(config, order.partner_id, uid, object_proxy, company_map),
            'date_order': order.date_order,
        }
        self._copy_fields(values, order, ('name', 'client_order_ref', 'origin', 'note', 'validity_date'))
        self._add_company(values, config, order.company_id, uid, object_proxy, company_map)
        self._add_currency(values, config, order.currency_id, uid, object_proxy)
        if 'user_id' in order._fields and order.user_id:
            values['user_id'] = self._remote_user_id(config, order.user_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_sale_order_line_values(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = {
            'order_id': self._remote_required_record(config, line.order_id, uid, object_proxy, company_map, category_map, template_map, 'sale.order'),
            'name': line.name or '/',
        }
        if line.display_type:
            values['display_type'] = line.display_type
            return values
        values.update({
            'product_id': self._remote_product_id(config, line.product_id, uid, object_proxy, company_map, category_map, template_map),
            'product_uom_qty': line.product_uom_qty,
            'price_unit': line.price_unit,
            'discount': line.discount,
        })
        self._add_uom(values, config, line.product_uom, uid, object_proxy, 'product_uom')
        self._add_taxes(values, config, line.tax_id, uid, object_proxy, 'tax_id')
        return self._clean_values(values)

    def _prepare_purchase_order_values(self, config, order, uid, object_proxy, company_map):
        values = {
            'partner_id': self._remote_partner_id(config, order.partner_id, uid, object_proxy, company_map),
            'date_order': order.date_order,
        }
        self._copy_fields(values, order, ('name', 'origin', 'notes', 'date_planned'))
        self._add_company(values, config, order.company_id, uid, object_proxy, company_map)
        self._add_currency(values, config, order.currency_id, uid, object_proxy)
        if 'user_id' in order._fields and order.user_id:
            values['user_id'] = self._remote_user_id(config, order.user_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_purchase_order_line_values(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = {
            'order_id': self._remote_required_record(config, line.order_id, uid, object_proxy, company_map, category_map, template_map, 'purchase.order'),
            'name': line.name or '/',
            'product_qty': line.product_qty,
            'price_unit': line.price_unit,
            'date_planned': line.date_planned,
        }
        if line.product_id:
            values['product_id'] = self._remote_product_id(config, line.product_id, uid, object_proxy, company_map, category_map, template_map)
        self._add_uom(values, config, line.product_uom, uid, object_proxy, 'product_uom')
        self._add_taxes(values, config, line.taxes_id, uid, object_proxy, 'taxes_id')
        return self._clean_values(values)

    def _prepare_stock_picking_values(self, config, picking, uid, object_proxy, company_map):
        values = {}
        self._copy_fields(values, picking, ('name', 'origin', 'scheduled_date', 'date_deadline', 'priority', 'note'))
        self._add_company(values, config, picking.company_id, uid, object_proxy, company_map)
        if picking.partner_id:
            values['partner_id'] = self._remote_partner_id(config, picking.partner_id, uid, object_proxy, company_map)
        if picking.location_id:
            values['location_id'] = self._find_remote_location_id(config, picking.location_id, uid, object_proxy)
        if picking.location_dest_id:
            values['location_dest_id'] = self._find_remote_location_id(config, picking.location_dest_id, uid, object_proxy)
        if picking.picking_type_id:
            values['picking_type_id'] = self._find_remote_picking_type_id(config, picking.picking_type_id, uid, object_proxy)
        if 'user_id' in picking._fields and picking.user_id:
            values['user_id'] = self._remote_user_id(config, picking.user_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_stock_move_values(self, config, move, uid, object_proxy, company_map, category_map, template_map):
        values = {'name': move.name or '/', 'product_uom_qty': move.product_uom_qty}
        self._add_company(values, config, move.company_id, uid, object_proxy, company_map)
        if move.picking_id:
            values['picking_id'] = self._remote_required_record(config, move.picking_id, uid, object_proxy, company_map, category_map, template_map, 'stock.picking')
        if move.product_id:
            values['product_id'] = self._remote_product_id(config, move.product_id, uid, object_proxy, company_map, category_map, template_map)
        self._add_uom(values, config, move.product_uom, uid, object_proxy, 'product_uom')
        if move.location_id:
            values['location_id'] = self._find_remote_location_id(config, move.location_id, uid, object_proxy)
        if move.location_dest_id:
            values['location_dest_id'] = self._find_remote_location_id(config, move.location_dest_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_stock_move_line_values(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = {}
        if line.move_id:
            values['move_id'] = self._remote_required_record(config, line.move_id, uid, object_proxy, company_map, category_map, template_map, 'stock.move')
        if line.picking_id:
            values['picking_id'] = self._remote_required_record(config, line.picking_id, uid, object_proxy, company_map, category_map, template_map, 'stock.picking')
        if line.product_id:
            values['product_id'] = self._remote_product_id(config, line.product_id, uid, object_proxy, company_map, category_map, template_map)
        if 'quantity' in line._fields:
            values['quantity'] = line.quantity
        elif 'qty_done' in line._fields:
            values['qty_done'] = line.qty_done
        self._add_uom(values, config, line.product_uom_id, uid, object_proxy, 'product_uom_id')
        if line.location_id:
            values['location_id'] = self._find_remote_location_id(config, line.location_id, uid, object_proxy)
        if line.location_dest_id:
            values['location_dest_id'] = self._find_remote_location_id(config, line.location_dest_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_account_move_values(self, config, move, uid, object_proxy, company_map):
        values = {'move_type': move.move_type, 'date': move.date}
        self._copy_fields(values, move, ('name', 'ref', 'invoice_date', 'invoice_date_due', 'narration'))
        self._add_company(values, config, move.company_id, uid, object_proxy, company_map)
        self._add_currency(values, config, move.currency_id, uid, object_proxy)
        if move.partner_id:
            values['partner_id'] = self._remote_partner_id(config, move.partner_id, uid, object_proxy, company_map)
        if move.journal_id:
            values['journal_id'] = self._find_remote_journal_id(config, move.journal_id, uid, object_proxy)
        if 'invoice_user_id' in move._fields and move.invoice_user_id:
            values['invoice_user_id'] = self._remote_user_id(config, move.invoice_user_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_account_move_line_values(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = {
            'move_id': self._remote_required_record(config, line.move_id, uid, object_proxy, company_map, category_map, template_map, 'account.move'),
            'name': line.name or '/',
            'debit': line.debit,
            'credit': line.credit,
            'quantity': line.quantity,
            'price_unit': line.price_unit,
        }
        self._add_company(values, config, line.company_id, uid, object_proxy, company_map)
        if line.account_id:
            values['account_id'] = self._find_remote_account_id(config, line.account_id, uid, object_proxy)
        if line.partner_id:
            values['partner_id'] = self._remote_partner_id(config, line.partner_id, uid, object_proxy, company_map)
        if line.product_id:
            values['product_id'] = self._remote_product_id(config, line.product_id, uid, object_proxy, company_map, category_map, template_map)
        self._add_taxes(values, config, line.tax_ids, uid, object_proxy, 'tax_ids')
        return self._clean_values(values)

    def _prepare_account_payment_values(self, config, payment, uid, object_proxy, company_map):
        values = {
            'payment_type': payment.payment_type,
            'partner_type': payment.partner_type,
            'amount': payment.amount,
            'date': payment.date,
        }
        self._copy_fields(values, payment, ('name', 'memo'))
        if 'ref' in payment._fields and payment.ref:
            values['ref'] = self._xmlrpc_value(payment.ref)
        self._add_company(values, config, payment.company_id, uid, object_proxy, company_map)
        self._add_currency(values, config, payment.currency_id, uid, object_proxy)
        if payment.partner_id:
            values['partner_id'] = self._remote_partner_id(config, payment.partner_id, uid, object_proxy, company_map)
        if payment.journal_id:
            values['journal_id'] = self._find_remote_journal_id(config, payment.journal_id, uid, object_proxy)
        if 'payment_method_line_id' in payment._fields and payment.payment_method_line_id:
            method_id = self._find_remote_payment_method_line_id(config, payment.payment_method_line_id, uid, object_proxy)
            if method_id:
                values['payment_method_line_id'] = method_id
        return self._clean_values(values)

    def _prepare_pos_order_values(self, config, order, uid, object_proxy, company_map):
        values = {
            'name': order.name,
            'amount_tax': order.amount_tax,
            'amount_total': order.amount_total,
            'amount_paid': order.amount_paid,
            'amount_return': order.amount_return,
            'date_order': order.date_order,
        }
        self._add_company(values, config, order.company_id, uid, object_proxy, company_map)
        self._add_currency(values, config, order.currency_id, uid, object_proxy)
        if order.partner_id:
            values['partner_id'] = self._remote_partner_id(config, order.partner_id, uid, object_proxy, company_map)
        if order.session_id:
            values['session_id'] = self._find_remote_pos_session_id(config, order.session_id, uid, object_proxy)
        if order.config_id:
            values['config_id'] = self._find_remote_pos_config_id(config, order.config_id, uid, object_proxy)
        if order.pricelist_id:
            pricelist_id = self._find_remote_pricelist_id(config, order.pricelist_id, uid, object_proxy)
            if pricelist_id:
                values['pricelist_id'] = pricelist_id
        if 'user_id' in order._fields and order.user_id:
            values['user_id'] = self._remote_user_id(config, order.user_id, uid, object_proxy)
        return self._clean_values(values)

    def _prepare_pos_order_line_values(self, config, line, uid, object_proxy, company_map, category_map, template_map):
        values = {
            'order_id': self._remote_required_record(config, line.order_id, uid, object_proxy, company_map, category_map, template_map, 'pos.order'),
            'full_product_name': line.full_product_name or line.product_id.display_name,
            'qty': line.qty,
            'price_unit': line.price_unit,
            'discount': line.discount,
            'price_subtotal': line.price_subtotal,
            'price_subtotal_incl': line.price_subtotal_incl,
        }
        if line.product_id:
            values['product_id'] = self._remote_product_id(config, line.product_id, uid, object_proxy, company_map, category_map, template_map)
        self._add_taxes(values, config, line.tax_ids, uid, object_proxy, 'tax_ids')
        return self._clean_values(values)

    def _prepare_pos_payment_values(self, config, payment, uid, object_proxy, company_map):
        values = {
            'pos_order_id': self._remote_required_record(config, payment.pos_order_id, uid, object_proxy, company_map, {}, {}, 'pos.order'),
            'amount': payment.amount,
            'payment_date': payment.payment_date,
        }
        if payment.payment_method_id:
            values['payment_method_id'] = self._find_remote_pos_payment_method_id(config, payment.payment_method_id, uid, object_proxy)
        self._copy_fields(values, payment, ('name',))
        return self._clean_values(values)

    def _remote_required_record(self, config, record, uid, object_proxy, company_map, category_map, template_map, model_name):
        if not record:
            raise ValueError(f"Missing required dependency for {model_name}")
        remote_id = self._mapped_remote_id(config, model_name, record.id)
        if remote_id:
            return remote_id
        if model_name == 'sale.order':
            return self._sync_sale_order(config, record, uid, object_proxy, company_map)
        if model_name == 'purchase.order':
            return self._sync_purchase_order(config, record, uid, object_proxy, company_map)
        if model_name == 'stock.picking':
            return self._sync_stock_picking(config, record, uid, object_proxy, company_map)
        if model_name == 'stock.move':
            return self._sync_stock_move(config, record, uid, object_proxy, company_map, category_map, template_map)
        if model_name == 'account.move':
            return self._sync_account_move(config, record, uid, object_proxy, company_map)
        if model_name == 'pos.order':
            return self._sync_pos_order(config, record, uid, object_proxy, company_map)
        raise ValueError(f"Unsupported required dependency {model_name}")

    def _remote_partner_id(self, config, partner, uid, object_proxy, company_map):
        if not partner:
            return False
        remote_id = self._mapped_remote_id(config, 'res.partner', partner.id)
        if remote_id:
            return remote_id
        return self._sync_partner(config, partner, uid, object_proxy, company_map)

    def _remote_product_id(self, config, product, uid, object_proxy, company_map, category_map, template_map):
        if not product:
            return False
        remote_id = self._mapped_remote_id(config, 'product.product', product.id)
        if remote_id:
            return remote_id
        return self._sync_product_variant(config, product, uid, object_proxy, company_map, category_map, template_map)

    def _copy_fields(self, values, record, field_names):
        for field_name in field_names:
            if field_name in record._fields and record[field_name]:
                values[field_name] = self._xmlrpc_value(record[field_name])

    def _add_company(self, values, config, company, uid, object_proxy, company_map):
        if not company:
            return
        remote_company_id = company_map.get(company.id) or self._find_remote_company_id(config, company, uid, object_proxy)
        if not remote_company_id:
            remote_company_id = self._sync_company(config, company, uid, object_proxy)
        company_map[company.id] = remote_company_id
        values['company_id'] = remote_company_id

    def _add_currency(self, values, config, currency, uid, object_proxy):
        if currency:
            remote_id = self._find_remote_currency_id(config, currency, uid, object_proxy)
            if remote_id:
                values['currency_id'] = remote_id

    def _add_uom(self, values, config, uom, uid, object_proxy, field_name):
        if uom:
            remote_id = self._find_remote_uom_id(config, uom, uid, object_proxy)
            if remote_id:
                values[field_name] = remote_id

    def _add_taxes(self, values, config, taxes, uid, object_proxy, field_name):
        remote_tax_ids = []
        for tax in taxes:
            remote_id = self._find_remote_tax_id(config, tax, uid, object_proxy)
            if remote_id:
                remote_tax_ids.append(remote_id)
        if remote_tax_ids:
            values[field_name] = [(6, 0, remote_tax_ids)]

    def _clean_values(self, values):
        return {
            key: self._xmlrpc_value(value)
            for key, value in values.items()
            if value is not None and value is not False
        }

    def _xmlrpc_value(self, value):
        if value is None or value is False:
            return False
        if isinstance(value, (list, tuple)):
            return [self._xmlrpc_value(item) for item in value]
        if isinstance(value, dict):
            return {key: self._xmlrpc_value(val) for key, val in value.items()}
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value
        if type(value) is str:
            return value
        return str(value)

    def _find_remote_company_id(self, config, company, uid, object_proxy):
        remote_id = self._mapped_remote_id(config, 'res.company', company.id)
        if remote_id:
            return remote_id
        ids = self._execute_kw(
            object_proxy,
            config,
            uid,
            'res.company',
            'search',
            [[('name', '=', company.name)]],
            {'limit': 1},
        )
        if ids:
            return ids[0]

        if len(config.local_company_ids) == 1:
            ids = self._execute_kw(
                object_proxy,
                config,
                uid,
                'res.company',
                'search',
                [[]],
                {'limit': 1},
            )
            return ids[0] if ids else False
        return False

    def _find_remote_partner_id(self, config, partner, uid, object_proxy, remote_company_id, remote_parent_id=False):
        remote_id = self._mapped_remote_id(config, 'res.partner', partner.id)
        if remote_id:
            return remote_id
        domains = []
        if partner.email:
            domains.append([('email', '=', partner.email)])
        if partner.vat and partner.vat != '/':
            domains.append([('vat', '=', partner.vat)])

        fallback = [('name', '=', partner.name or partner.display_name)]
        if remote_parent_id:
            fallback.append(('parent_id', '=', remote_parent_id))
        if remote_company_id:
            fallback.append(('company_id', '=', remote_company_id))
        domains.append(fallback)

        for domain in domains:
            ids = self._execute_kw(
                object_proxy,
                config,
                uid,
                'res.partner',
                'search',
                [domain],
                {'limit': 1},
            )
            if ids:
                return ids[0]
        return False

    def _find_remote_parent_partner_id(self, config, parent, uid, object_proxy, company_map):
        local_company = self.env['res.company'].search([('partner_id', '=', parent.id)], limit=1)
        if local_company:
            remote_company_id = company_map.get(local_company.id)
            if not remote_company_id:
                remote_company_id = self._find_remote_company_id(config, local_company, uid, object_proxy)
                if not remote_company_id:
                    remote_company_id = self._sync_company(config, local_company, uid, object_proxy)
                company_map[local_company.id] = remote_company_id
            return self._get_remote_company_partner_id(config, remote_company_id, uid, object_proxy)

        return self._find_remote_partner_id(config, parent, uid, object_proxy, False)

    def _get_remote_company_partner_id(self, config, remote_company_id, uid, object_proxy):
        values = self._execute_kw(
            object_proxy,
            config,
            uid,
            'res.company',
            'read',
            [[remote_company_id], ['partner_id']],
        )
        if not values:
            return False
        partner_value = values[0].get('partner_id')
        return partner_value[0] if partner_value else False

    def _find_remote_product_category_id(self, config, category, uid, object_proxy, remote_parent_id):
        remote_id = self._mapped_remote_id(config, 'product.category', category.id)
        if remote_id:
            return remote_id
        domain = [('name', '=', category.name)]
        if remote_parent_id:
            domain.append(('parent_id', '=', remote_parent_id))
        elif category.parent_id:
            domain.append(('parent_id', '=', False))

        ids = self._execute_kw(
            object_proxy,
            config,
            uid,
            'product.category',
            'search',
            [domain],
            {'limit': 1},
        )
        return ids[0] if ids else False

    def _find_remote_product_template_id(self, config, template, uid, object_proxy, remote_company_id):
        remote_id = self._mapped_remote_id(config, 'product.template', template.id)
        if remote_id:
            return remote_id
        domains = []
        if 'default_code' in template._fields and template.default_code:
            domains.append([('default_code', '=', template.default_code)])
        if 'barcode' in template._fields and template.barcode:
            domains.append([('barcode', '=', template.barcode)])

        fallback = [('name', '=', template.name or template.display_name)]
        if remote_company_id:
            fallback.append(('company_id', '=', remote_company_id))
        domains.append(fallback)

        for domain in domains:
            ids = self._execute_kw(
                object_proxy,
                config,
                uid,
                'product.template',
                'search',
                [domain],
                {'limit': 1},
            )
            if ids:
                return ids[0]
        return False

    def _find_remote_product_variant_id(self, config, product, uid, object_proxy, remote_template_id):
        remote_id = self._mapped_remote_id(config, 'product.product', product.id)
        if remote_id:
            return remote_id
        domains = []
        if 'default_code' in product._fields and product.default_code:
            domains.append([('default_code', '=', product.default_code)])
        if 'barcode' in product._fields and product.barcode:
            domains.append([('barcode', '=', product.barcode)])
        if remote_template_id:
            domains.append([('product_tmpl_id', '=', remote_template_id)])

        for domain in domains:
            ids = self._execute_kw(
                object_proxy,
                config,
                uid,
                'product.product',
                'search',
                [domain],
                {'limit': 1},
            )
            if ids:
                return ids[0]
        return False

    def _find_remote_country_id(self, config, country, uid, object_proxy):
        if not country:
            return False

        domain = [('code', '=', country.code)] if country.code else [('name', '=', country.name)]
        ids = self._execute_kw(
            object_proxy,
            config,
            uid,
            'res.country',
            'search',
            [domain],
            {'limit': 1},
        )
        return ids[0] if ids else False

    def _find_remote_state_id(self, config, state, remote_country_id, uid, object_proxy):
        if not state:
            return False

        domain = [('name', '=', state.name)]
        if remote_country_id:
            domain.append(('country_id', '=', remote_country_id))
        ids = self._execute_kw(
            object_proxy,
            config,
            uid,
            'res.country.state',
            'search',
            [domain],
            {'limit': 1},
        )
        return ids[0] if ids else False

    def _find_remote_uom_id(self, config, uom, uid, object_proxy):
        if not uom:
            return False

        domain = [('name', '=', uom.name)]
        ids = self._execute_kw(
            object_proxy,
            config,
            uid,
            'uom.uom',
            'search',
            [domain],
            {'limit': 1},
        )
        return ids[0] if ids else False

    def _find_remote_currency_id(self, config, currency, uid, object_proxy):
        if not currency:
            return False
        return self._remote_search(object_proxy, config, uid, 'res.currency', [('name', '=', currency.name)])

    def _find_remote_tax_id(self, config, tax, uid, object_proxy):
        if not tax:
            return False
        domain = [('name', '=', tax.name), ('amount', '=', tax.amount), ('type_tax_use', '=', tax.type_tax_use)]
        return self._remote_search(object_proxy, config, uid, 'account.tax', domain)

    def _find_remote_account_id(self, config, account, uid, object_proxy):
        if not account:
            return False
        return self._remote_search(object_proxy, config, uid, 'account.account', [('code', '=', account.code)])

    def _find_remote_journal_id(self, config, journal, uid, object_proxy):
        if not journal:
            return False
        remote_id = self._remote_search(object_proxy, config, uid, 'account.journal', [('code', '=', journal.code)])
        return remote_id or self._remote_search(object_proxy, config, uid, 'account.journal', [('name', '=', journal.name)])

    def _find_remote_payment_method_line_id(self, config, method_line, uid, object_proxy):
        if not method_line:
            return False
        return self._remote_search(object_proxy, config, uid, 'account.payment.method.line', [('name', '=', method_line.name)])

    def _find_remote_location_id(self, config, location, uid, object_proxy):
        if not location:
            return False
        if 'complete_name' in location._fields:
            remote_id = self._remote_search(object_proxy, config, uid, 'stock.location', [('complete_name', '=', location.complete_name)])
            if remote_id:
                return remote_id
        return self._remote_search(object_proxy, config, uid, 'stock.location', [('name', '=', location.name)])

    def _find_remote_picking_type_id(self, config, picking_type, uid, object_proxy):
        if not picking_type:
            return False
        domain = [('code', '=', picking_type.code), ('name', '=', picking_type.name)]
        remote_id = self._remote_search(object_proxy, config, uid, 'stock.picking.type', domain)
        return remote_id or self._remote_search(object_proxy, config, uid, 'stock.picking.type', [('name', '=', picking_type.name)])

    def _find_remote_pos_config_id(self, config, pos_config, uid, object_proxy):
        if not pos_config:
            return False
        return self._remote_search(object_proxy, config, uid, 'pos.config', [('name', '=', pos_config.name)])

    def _find_remote_pos_session_id(self, config, session, uid, object_proxy):
        if not session:
            return False
        remote_id = self._remote_search(object_proxy, config, uid, 'pos.session', [('name', '=', session.name)])
        if remote_id:
            return remote_id
        remote_config_id = self._find_remote_pos_config_id(config, session.config_id, uid, object_proxy)
        if remote_config_id:
            return self._remote_search(object_proxy, config, uid, 'pos.session', [('config_id', '=', remote_config_id)])
        return False

    def _find_remote_pos_payment_method_id(self, config, method, uid, object_proxy):
        if not method:
            return False
        return self._remote_search(object_proxy, config, uid, 'pos.payment.method', [('name', '=', method.name)])

    def _find_remote_pricelist_id(self, config, pricelist, uid, object_proxy):
        if not pricelist:
            return False
        return self._remote_search(object_proxy, config, uid, 'product.pricelist', [('name', '=', pricelist.name)])

    def _remote_user_id(self, config, user, uid, object_proxy):
        if not config.sync_responsible_users or not user:
            return False

        remote_id = self._mapped_remote_user_by_rule(config, user, uid, object_proxy)
        if remote_id:
            return remote_id

        remote_id = self._find_remote_user_id(config, user, uid, object_proxy)
        if remote_id:
            return remote_id

        return self._fallback_remote_user_id(config, uid, object_proxy)

    def _mapped_remote_user_by_rule(self, config, user, uid, object_proxy):
        if user.id in config.unknown_local_user_ids.ids:
            return self._fallback_remote_user_id(config, uid, object_proxy)

        mapping = config.user_mapping_ids.filtered(lambda line: line.local_user_id.id == user.id)[:1]
        if not mapping:
            return False

        if mapping.mapping_type == 'fallback':
            return self._fallback_remote_user_id(config, uid, object_proxy)

        if mapping.mapping_type == 'remote':
            remote_id = self._find_remote_user_by_reference(
                config,
                mapping.remote_user_login,
                mapping.remote_user_name,
                uid,
                object_proxy,
            )
            return remote_id or self._fallback_remote_user_id(config, uid, object_proxy)

        return self._find_remote_user_id(config, user, uid, object_proxy)

    def _find_remote_user_id(self, config, user, uid, object_proxy):
        if not user:
            return False

        return self._find_remote_user_by_reference(
            config,
            user.login if 'login' in user._fields else False,
            user.name,
            uid,
            object_proxy,
            partner_email=user.partner_id.email if user.partner_id else False,
        )

    def _find_remote_user_by_reference(
        self,
        config,
        login,
        name,
        uid,
        object_proxy,
        partner_email=False,
    ):
        search_values = []
        if login:
            search_values.append(('login', login))
        if partner_email:
            search_values.append(('login', partner_email))
        if name:
            search_values.append(('name', name))

        seen = set()
        for field_name, value in search_values:
            key = (field_name, value)
            if key in seen:
                continue
            seen.add(key)
            remote_id = self._remote_search(object_proxy, config, uid, 'res.users', [(field_name, '=', value)])
            if remote_id:
                return remote_id
        return False

    def _fallback_remote_user_id(self, config, uid, object_proxy):
        fallback_login = (config.fallback_remote_user_login or '').strip()
        fallback_name = (config.fallback_remote_user_name or '').strip()

        if fallback_login:
            remote_id = self._remote_search(object_proxy, config, uid, 'res.users', [('login', '=', fallback_login)])
            if remote_id:
                return remote_id
        if fallback_name:
            remote_id = self._remote_search(object_proxy, config, uid, 'res.users', [('name', '=', fallback_name)])
            if remote_id:
                return remote_id

        _logger.warning(
            "Fallback remote user was not found for config %s. Using authenticated remote user id %s.",
            config.name,
            uid,
        )
        return uid

    def schedule_sync(self):
        configs = self.env['odoo.sh.sync.config'].search([('active', '=', True)])
        for config in configs:
            try:
                self.execute_sync(config.id)
            except Exception as error:
                _logger.error("Sync failed for %s: %s", config.name, error)
