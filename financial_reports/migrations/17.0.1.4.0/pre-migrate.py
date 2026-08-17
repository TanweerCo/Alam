# -*- coding: utf-8 -*-
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Force-remove any stored/overridden copies of the financial_reports
    views and report templates so Odoo reloads them cleanly from the XML
    files in the module. This fixes the case where a view was edited in the
    database (or marked non-updatable) and a normal module upgrade keeps
    serving the stale database copy instead of the file version.
    """
    if not version:
        return

    xmlids = [
        'financial_reports.view_trial_balance_2_filter_form',
        'financial_reports.view_profit_loss_filter_form',
        'financial_reports.report_trial_balance_2_template',
        'financial_reports.report_profit_loss_document',
    ]

    for xmlid in xmlids:
        module, name = xmlid.split('.', 1)
        cr.execute(
            "SELECT res_id, model FROM ir_model_data WHERE module=%s AND name=%s",
            (module, name),
        )
        row = cr.fetchone()
        if not row:
            continue
        res_id, model = row
        table = model.replace('.', '_')
        try:
            cr.execute("DELETE FROM %s WHERE id=%%s" % table, (res_id,))
            cr.execute(
                "DELETE FROM ir_model_data WHERE module=%s AND name=%s",
                (module, name),
            )
            _logger.info("financial_reports migration: cleared stale %s (%s id=%s)", xmlid, model, res_id)
        except Exception as exc:  # pragma: no cover - defensive
            _logger.warning("financial_reports migration: could not clear %s: %s", xmlid, exc)
