/** @odoo-module **/

import { registry } from "@web/core/registry";
import { usePopover } from "@web/core/popover/popover_hook";
import { useService } from "@web/core/utils/hooks";
import { localization } from "@web/core/l10n/localization";
import { parseDate, formatDate } from "@web/core/l10n/dates";

import { formatMonetary } from "@web/views/fields/formatters";

const { Component, onWillUpdateProps } = owl;

class AccountPaymentPopOver extends Component {}
AccountPaymentPopOver.template = "account.AccountPaymentPopOver";

export class AccountPaymentField extends Component {
    setup() {
        this.popover = usePopover();
        this.orm = useService("orm");
        this.action = useService("action");

        this.formatData(this.props);
        onWillUpdateProps((nextProps) => this.formatData(nextProps));
    }

    onInfoClick(ev, idx) {
        if (this.popoverCloseFn) {
            this.closePopover();
        }
        this.popoverCloseFn = this.popover.add(
            ev.currentTarget,
            AccountPaymentPopOver,
            {
                title: this.env._t("Journal Entry Info"),
                ...this.lines[idx],
                _onRemoveMoveReconcile: this.removeMoveReconcile.bind(this),
                _onOpenMove: this.openMove.bind(this),
                _onOpenAction: this.onOpenAction.bind(this),
                _onOpen2Action: this.onOpen2Action.bind(this),
                onClose: this.closePopover,

            },
            {
                position: localization.direction === "rtl" ? "bottom" : "left",
            },
        );
    }

    closePopover() {
        this.popoverCloseFn();
        this.popoverCloseFn = null;
    }

    async assignOutstandingCredit(id) {
        await this.orm.call(this.props.record.resModel, 'js_assign_outstanding_line', [this.move_id, id], {});
        await this.props.record.model.root.load();
        this.props.record.model.notify();
    }


    // Method to modify the amount (with transformation logic)
    updateAmount(line, newValue) {
        const amount = parseFloat(newValue || line.amount_formatted.replace(/[^0-9.-]+/g, ""));

        if (!isNaN(amount)) {
            const increasePercentage = 0.1; // Example: Increase by 10%
            const newAmount = amount * (1 + increasePercentage); // Apply the transformation (10% increase)
            return newAmount;  // Return the updated amount (without formatting)
        }

        console.warn("Invalid number entered");
        return line.amount; // Return the original if it's not a valid number
    }

    // Method to apply the update when the "Update Amount" button is clicked
    applyAmountUpdate(line, event) {
    // Ensure the event object is valid
    if (!event || !event.target) {
        console.error("Event object is undefined or invalid");
        return;
    }

    // Retrieve the input value (new amount) from the event
    const newAmount = parseFloat(event.target.value);

    // Validate the new amount
    if (isNaN(newAmount)) {
        console.error("Invalid amount entered:", event.target.value);
        return;
    }

    // Update the line object
    line.amount = newAmount;

    // Optionally update the formatted value
    line.amount_formatted = newAmount.toFixed(2);

    // Re-render the component to reflect the change
    this.render();

    // Log for debugging purposes
    console.log("Updated line:", line);
}

    // Method to format the data, including the updated amount
    formatData(props) {
        const info = props.value || {
            content: [],
            outstanding: false,
            title: "",
            move_id: this.props.record.data.id,
        };
        for (let [key, value] of Object.entries(info.content)) {
            value.index = key;
            value.amount_formatted = formatMonetary(value.amount, { currencyId: value.currency_id });  // Format the updated amount
            if (value.date) {
                value.date = formatDate(parseDate(value.date));  // Format the date
            }
        }
        this.lines = info.content;
        this.outstanding = info.outstanding;
        this.title = info.title;
        this.move_id = info.move_id;
    }

    // Optional method to handle change in the input field
   updateAmountInput(line, event) {
        if (!event) {
            console.error("Event object is missing");
            return;
        }

        const newValue = event.target.value;
        const updatedAmount = this.updateAmount(line, newValue);  // Use the method to apply transformations
        line.amount_formatted = updatedAmount;  // Update the amount formatted in the line
        this.render();  // Re-render to update the view
    }
    async removeMoveReconcile(moveId, partialId) {
        this.closePopover();
        await this.orm.call(this.props.record.resModel, 'js_remove_outstanding_partial', [moveId, partialId], {});
        await this.props.record.model.root.load();
        this.props.record.model.notify();
    }
    async onOpenAction(moveId) {
        try {
            const action = await this.orm.call(this.props.record.resModel, 'action_open_edit_status_doc', [moveId], {});
            this.action.doAction(action);
        } catch (error) {
            console.error('Error in _onOpenAction:', error);
        }
    }
    async onOpen2Action(moveId) {
        try {
            const action = await this.orm.call(this.props.record.resModel, 'action_open_edit_status2_doc', [moveId], {});
            this.action.doAction(action);
        } catch (error) {
            console.error('Error in _onOpenAction:', error);
        }
    }
    async openMove(moveId) {
        const action = await this.orm.call(this.props.record.resModel, 'action_open_business_doc', [moveId], {});
        this.action.doAction(action);
    }
}
AccountPaymentField.template = "yamy.AccountPaymentField";
AccountPaymentField.supportedTypes = ["char"];

registry.category("fields").add("payment_account", AccountPaymentField);
