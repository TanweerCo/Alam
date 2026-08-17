# -*- coding: utf-8 -*-
from odoo import api, models


class ReportQBCashFlowStatement(models.AbstractModel):
    _name = "report.financial_reports.statement"
    _description = "QB Cash Flow Statement PDF Report"

    @api.model
    def _get_report_values(self, docids, data=None):
        report = self.env["qb.cash.flow.statement"].browse(docids[:1])
        if not report:
            return {}
        report.action_search()
        return {
            "doc_ids": report.ids,
            "doc_model": "qb.cash.flow.statement",
            "docs": report,
            "data": report._get_report_data(),
        }
