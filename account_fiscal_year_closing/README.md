Professional Fiscal Year Closing for Odoo 17 Community

This version is controlled and audit-safe:
- Fiscal year periods are generated automatically; manual creation/edit/delete is blocked.
- Empty fiscal years are hidden from the closing workflow and cannot be selected.
- Closing records cannot be manually created or deleted; use Fiscal Years to Close -> Create/Open Closing.
- Closing setup fields are locked after automatic creation to avoid manipulation.
- Snapshot lines and audit logs are immutable.
- Posted entries and journal items inside closed years are protected.
- Posting into closed fiscal years is blocked unless done by the closing workflow.
- Reopening supports reversal or settlement-account method.
