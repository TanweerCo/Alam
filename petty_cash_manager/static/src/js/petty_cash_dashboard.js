/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

export class PettyCashDashboard extends Component {
    setup() {
    this.orm = useService("orm");
    this.action = useService("action");

    // Bind handlers
    this.loadData = this.loadData.bind(this);
    this.onCardChange = this.onCardChange.bind(this);
    this.onDateFromChange = this.onDateFromChange.bind(this);
    this.onDateToChange = this.onDateToChange.bind(this);

    this.applyDateFilter = this.applyDateFilter.bind(this); // ✅ FIX

    this.openRequests = this.openRequests.bind(this);
    this.openPayments = this.openPayments.bind(this);
    this.openSubmissions = this.openSubmissions.bind(this);
    this.openCards = this.openCards.bind(this);

    this.openLedger = this.openLedger.bind(this);
    this.openAccountLines = this.openAccountLines.bind(this);

    this.state = useState({
        loading: true,
        data: null,
        error: null,
        filters: {
            card_id: null,
            date_from: null,
            date_to: null,
        },
    });

    onWillStart(async () => {
        await this.loadData();
    });
}

    async loadData() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const kwargs = {};
            if (this.state.filters.card_id) kwargs.card_id = this.state.filters.card_id;
            if (this.state.filters.date_from) kwargs.date_from = this.state.filters.date_from;
            if (this.state.filters.date_to) kwargs.date_to = this.state.filters.date_to;

            const data = await this.orm.call("petty.cash.request", "get_dashboard_data", [], kwargs);
            this.state.data = data;

            // initialize filters from server on first load
            if (data?.filters) {
                this.state.filters.card_id = data.filters.card_id || null;
                this.state.filters.date_from = data.filters.date_from || null;
                this.state.filters.date_to = data.filters.date_to || null;
            }
        } catch (e) {
            this.state.error = e?.message || String(e);
        } finally {
            this.state.loading = false;
        }
    }

    onCardChange(ev) {
        const val = ev.target.value ? parseInt(ev.target.value, 10) : null;
        this.state.filters.card_id = Number.isFinite(val) ? val : null;
        this.loadData();
    }

    onDateFromChange(ev) {
        this.state.filters.date_from = ev.target.value || null;
    }

    onDateToChange(ev) {
        this.state.filters.date_to = ev.target.value || null;
    }

    async applyDateFilter() {
        await this.loadData();
    }

    // -------------------------
    // Navigation actions
    // -------------------------
    async openCards() {
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Petty Cash Cards",
            res_model: "petty.cash.card",
            views: [[false, "tree"], [false, "form"]],
            view_mode: "tree,form",
            target: "current",
            domain: [],
        });
    }

    async openRequests(status) {
        const domain = [];
        if (status) domain.push(["state", "=", status]);

        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Petty Cash Requests",
            res_model: "petty.cash.request",
            views: [[false, "tree"], [false, "form"]],
            view_mode: "tree,form",
            target: "current",
            domain,
        });
    }

    async openPayments() {
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Petty Cash Payments",
            res_model: "petty.cash.payment",
            views: [[false, "tree"], [false, "form"]],
            view_mode: "tree,form",
            target: "current",
            domain: [],
        });
    }

    async openSubmissions() {
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Petty Cash Submissions",
            res_model: "petty.cash.submission",
            views: [[false, "tree"], [false, "form"]],
            view_mode: "tree,form",
            target: "current",
            domain: [],
        });
    }

    // -------------------------
    // Ledger drill-down
    // -------------------------
    async openLedger(kind = "all") {
        const d = this.state.data;
        const domain = [
            ["parent_state", "=", "posted"],
            ["company_id", "=", d.company_id],
        ];

        if (d.petty_account_ids?.length) {
            domain.push(["account_id", "in", d.petty_account_ids]);
        }

        // date filter (period in server response)
        if (d.period_start) domain.push(["date", ">=", d.period_start]);
        if (d.period_end) domain.push(["date", "<=", d.period_end]);

        if (kind === "debit") domain.push(["debit", ">", 0]);
        if (kind === "credit") domain.push(["credit", ">", 0]);

        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Petty Cash Ledger",
            res_model: "account.move.line",
            views: [[false, "tree"], [false, "form"]],
            view_mode: "tree,form",
            target: "current",
            domain,
            context: {
                search_default_group_by_move: 1,
            },
        });
    }

    async openAccountLines(accountId, direction = null) {
        const d = this.state.data;
        const domain = [
            ["parent_state", "=", "posted"],
            ["company_id", "=", d.company_id],
            ["account_id", "=", accountId],
        ];

        if (d.period_start) domain.push(["date", ">=", d.period_start]);
        if (d.period_end) domain.push(["date", "<=", d.period_end]);

        if (direction === "debit") domain.push(["debit", ">", 0]);
        if (direction === "credit") domain.push(["credit", ">", 0]);

        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Journal Items",
            res_model: "account.move.line",
            views: [[false, "tree"], [false, "form"]],
            view_mode: "tree,form",
            target: "current",
            domain,
            context: { search_default_group_by_move: 1 },
        });
    }
}

PettyCashDashboard.template = "petty_cash_manager.PettyCashDashboard";
registry.category("actions").add("petty_cash_dashboard", PettyCashDashboard);
