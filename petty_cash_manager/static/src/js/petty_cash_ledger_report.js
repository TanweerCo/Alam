/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

export class PettyCashLedgerReport extends Component {
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");

        this.load = this.load.bind(this);
        this.onCardChange = this.onCardChange.bind(this);
        this.onDateFromChange = this.onDateFromChange.bind(this);
        this.onDateToChange = this.onDateToChange.bind(this);
        this.onTargetChange = this.onTargetChange.bind(this);
        this.onGroupToggle = this.onGroupToggle.bind(this);
        this.onApply = this.onApply.bind(this);
        this.exportPdf = this.exportPdf.bind(this);
        this.exportXlsx = this.exportXlsx.bind(this);
        this.toggleMove = this.toggleMove.bind(this);

        this.state = useState({
            loading: true,
            error: null,
            data: null,
            filters: {
                card_id: null,
                date_from: null,
                date_to: null,
                target_move: "posted",
                group_by_move: true,
            },
            unfold: {}, // move_id -> bool
        });

        onWillStart(async () => {
            await this.load();
        });
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const f = this.state.filters;
            const data = await this.orm.call("petty.cash.ledger.report", "get_report_data", [], {
                card_id: f.card_id,
                date_from: f.date_from,
                date_to: f.date_to,
                target_move: f.target_move,
                group_by_move: f.group_by_move,
            });
            this.state.data = data;

            // init filters from server
            if (data?.filters) {
                this.state.filters.card_id = data.filters.card_id || null;
                this.state.filters.date_from = data.filters.date_from || null;
                this.state.filters.date_to = data.filters.date_to || null;
                this.state.filters.target_move = data.filters.target_move || "posted";
                this.state.filters.group_by_move = !!data.filters.group_by_move;
            }
            // default unfold all (first 10)
            this.state.unfold = {};
            if (data?.grouped?.length) {
                for (const g of data.grouped.slice(0, 10)) {
                    this.state.unfold[g.move_id] = true;
                }
            }
        } catch (e) {
            this.state.error = e?.message || String(e);
        } finally {
            this.state.loading = false;
        }
    }

    onCardChange(ev) {
        const v = ev.target.value ? parseInt(ev.target.value, 10) : null;
        this.state.filters.card_id = Number.isFinite(v) ? v : null;
    }
    onDateFromChange(ev) { this.state.filters.date_from = ev.target.value || null; }
    onDateToChange(ev) { this.state.filters.date_to = ev.target.value || null; }
    onTargetChange(ev) { this.state.filters.target_move = ev.target.value || "posted"; }
    onGroupToggle(ev) { this.state.filters.group_by_move = !!ev.target.checked; }

    async onApply() { await this.load(); }

    toggleMove(ev) {
        const moveId = parseInt(ev.currentTarget?.dataset?.moveId || "0", 10);
        if (!moveId) return;
        this.state.unfold[moveId] = !this.state.unfold[moveId];
    }

    async exportPdf() {
        const f = this.state.filters;
        if (!f.card_id) return;
        const act = await this.orm.call("petty.cash.ledger.report", "export_pdf", [], {
            card_id: f.card_id,
            date_from: f.date_from,
            date_to: f.date_to,
            target_move: f.target_move,
            group_by_move: f.group_by_move,
        });
        await this.action.doAction(act);
    }

    async exportXlsx() {
        const f = this.state.filters;
        if (!f.card_id) return;
        const act = await this.orm.call("petty.cash.ledger.report", "export_xlsx", [], {
            card_id: f.card_id,
            date_from: f.date_from,
            date_to: f.date_to,
            target_move: f.target_move,
            group_by_move: f.group_by_move,
        });
        await this.action.doAction(act);
    }
}

PettyCashLedgerReport.template = "petty_cash_manager.PettyCashLedgerReport";
registry.category("actions").add("petty_cash_ledger_report", PettyCashLedgerReport);
