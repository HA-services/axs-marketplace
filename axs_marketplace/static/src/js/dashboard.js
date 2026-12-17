/** @odoo-module **/
/*
 * Marketplace dashboard: key figures compared to the period before, approvals waiting, top products and sellers,
 * order status and recent seller orders.
 *
 * The component renders an empty container; the content is built with plain DOM elements, so that the same code runs
 * with every OWL version of Odoo 16 to 20. Texts from the database are set as text.
 */
import * as owl from "@odoo/owl";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";

let counter = 0;

function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
        if (value === null || value === undefined || value === false) {
            continue;
        }
        if (key.startsWith("on") && typeof value === "function") {
            el.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (key === "text") {
            el.textContent = value;
        } else {
            el.setAttribute(key, value === true ? "" : value);
        }
    }
    for (const child of children.flat()) {
        if (child === null || child === undefined || child === false) {
            continue;
        }
        el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
}

export class AxmDashboard extends owl.Component {
    static template = "axs_marketplace.Dashboard";

    setup() {
        this.uid = `axm-dashboard-${++counter}`;
        this.orm = this.env.services.orm;
        this.action = this.env.services.action;
        this.period = "month";
        this.sellerId = false;
        owl.onMounted(() => {
            this.el = document.querySelector(`[data-axm-dashboard="${this.uid}"]`);
            this.load();
        });
    }

    async load() {
        if (!this.el) {
            return;
        }
        this.el.classList.add("o_axm_loading");
        if (!this.data) {
            this.el.replaceChildren(h("div", { class: "o_axm_dash_empty" },
                h("span", { class: "spinner-border spinner-border-sm", role: "status" }), " ", _t("Loading the dashboard...")));
        }
        this.data = await this.orm.call("axm.dashboard", "axm_data", [this.period, this.sellerId]);
        this.el.classList.remove("o_axm_loading");
        if (this.el.isConnected) {
            this.draw();
        }
    }

    money(value) {
        const currency = this.data.currency;
        const amount = Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        return currency.position === "before" ? `${currency.symbol} ${amount}` : `${amount} ${currency.symbol}`;
    }

    open(resModel, name, domain, views = [[false, "list"], [false, "form"]], resId = false) {
        const action = { type: "ir.actions.act_window", name, res_model: resModel, domain, views, target: "current" };
        if (resId) {
            action.res_id = resId;
            action.views = [[false, "form"]];
        }
        return this.action.doAction(action);
    }

    draw() {
        const d = this.data;
        const periods = [["week", _t("7 days")], ["month", _t("30 days")], ["year", _t("12 months")], ["all", _t("All time")]];
        const head = h("div", { class: "o_axm_dash_head" },
            h("div", {},
                h("h1", { text: d.seller_name ? `${_t("Marketplace")}: ${d.seller_name}` : _t("Marketplace") }),
                h("div", { class: "text-muted small", text: _t("Compared to the period before") })),
            h("div", { class: "o_axm_dash_filters" },
                d.officer ? h("select", {
                    class: "form-select form-select-sm o_axm_dash_seller", "aria-label": _t("Seller"),
                    onChange: (ev) => {
                        this.sellerId = Number(ev.target.value) || false;
                        this.load();
                    },
                }, h("option", { value: "", text: _t("All sellers") }),
                ...d.sellers.map((s) => h("option", { value: s.id, text: s.name, selected: s.id === d.seller_id }))) : null,
                h("div", { class: "btn-group btn-group-sm", role: "group" },
                    ...periods.map(([key, label]) => h("button", {
                        type: "button", class: `btn ${d.period === key ? "btn-primary" : "btn-outline-secondary"} o_axm_period_${key}`,
                        onClick: () => {
                            this.period = key;
                            this.load();
                        },
                    }, label))),
                h("button", { type: "button", class: "btn btn-sm btn-outline-secondary o_axm_dash_refresh", title: _t("Refresh"),
                    onClick: () => this.load() }, _t("Refresh"))));

        const sellerDomain = d.seller_id ? [["seller_id", "=", d.seller_id]] : [];
        const cards = h("div", { class: "o_axm_dash_cards" }, ...d.cards.map((card) => h("button", {
            type: "button", class: `o_axm_dash_card o_axm_dash_card_${card.key}`,
            onClick: () => card.key === "products"
                ? this.open("product.template", _t("Marketplace Products"),
                    d.seller_id ? [["axm_seller_id", "=", d.seller_id]] : [["axm_seller_id", "!=", false]])
                : this.open("axm.sub.order", _t("Seller Orders"), sellerDomain),
        },
        h("span", { class: "o_axm_dash_label", text: card.label }),
        h("span", { class: "o_axm_dash_value", text: card.money ? this.money(card.value) : String(card.value) }),
        card.change === null ? h("span", { class: "o_axm_dash_change text-muted", text: d.period === "all" ? "" : _t("no data before") })
            : h("span", {
                class: `o_axm_dash_change ${card.change >= 0 ? "o_axm_up" : "o_axm_down"}`,
                text: `${card.change >= 0 ? "+" : ""}${card.change}%`,
            }))));

        const pendingItems = [
            ["sellers", _t("Sellers to approve"), "res.partner", [["axm_seller_state", "=", "pending"]]],
            ["products", _t("Products to approve"), "product.template", [["axm_state", "=", "pending"]]],
            ["stock", _t("Stock requests"), "axm.stock.request", [["state", "=", "requested"]]],
            ["payments", _t("Payments to process"), "axm.payment", [["state", "in", ["requested", "progress", "approved"]]]],
            ["reviews", _t("Reviews to moderate"), "axm.seller.review", [["state", "=", "pending"]]],
        ];
        const pending = d.officer ? h("section", { class: "o_axm_dash_section" },
            h("h2", { text: _t("Waiting for you") }),
            h("div", { class: "o_axm_dash_pending" }, ...pendingItems.map(([key, label, model, domain]) => h("button", {
                type: "button", class: `o_axm_dash_pending_item ${d.pending[key] ? "o_axm_has" : ""}`, "data-key": key,
                onClick: () => this.open(model, label, domain),
            }, h("strong", { text: String(d.pending[key]) }), h("span", { text: label }))))) : null;

        const table = (title, columns, rows, empty, onRow) => h("section", { class: "o_axm_dash_section" },
            h("h2", { text: title }),
            rows.length ? h("table", { class: "table table-sm table-hover mb-0" },
                h("thead", {}, h("tr", {}, ...columns.map(([label, cls]) => h("th", { class: cls || "", text: label })))),
                h("tbody", {}, ...rows.map((row) => h("tr", { class: onRow ? "o_axm_click" : "", onClick: onRow ? () => onRow(row) : null },
                    ...row.cells.map(([value, cls]) => h("td", { class: cls || "", text: value }))))))
                : h("p", { class: "text-muted mb-0", text: empty }));

        const topProducts = table(_t("Top products"), [[_t("Product")], [_t("Quantity"), "text-end"], [_t("Sales"), "text-end"]],
            d.top_products.map((p) => ({ cells: [[p.name], [String(p.qty), "text-end"], [this.money(p.amount), "text-end"]] })),
            _t("No sale in this period."));
        const side = d.officer && !d.seller_id
            ? table(_t("Top sellers"), [[_t("Seller")], [_t("Rating"), "text-end"], [_t("Sales"), "text-end"]],
                d.top_sellers.map((s) => ({ id: s.id, cells: [[s.name], [s.rating ? `${s.rating} / 5` : "", "text-end"], [this.money(s.amount), "text-end"]] })),
                _t("No sale in this period."), (row) => this.open("res.partner", _t("Sellers"), [], undefined, row.id))
            : d.balance ? h("section", { class: "o_axm_dash_section" }, h("h2", { text: _t("Balance") }),
                h("dl", { class: "o_axm_dash_balance" },
                    ...[[_t("Available"), d.balance.available], [_t("Waiting period"), d.balance.waiting],
                        [_t("Requested"), d.balance.engaged], [_t("Paid"), d.balance.paid]].map(([label, value]) =>
                        [h("dt", { text: label }), h("dd", { text: this.money(value) })]))) : null;

        const total = Math.max(1, ...d.order_status.map((s) => s.count));
        const status = h("section", { class: "o_axm_dash_section" }, h("h2", { text: _t("Seller orders by status") }),
            ...d.order_status.map((s) => h("div", { class: "o_axm_dash_bar" },
                h("span", { class: "o_axm_dash_bar_label", text: s.label }),
                h("span", { class: "o_axm_dash_bar_track" }, h("span", { class: `o_axm_dash_bar_fill o_axm_state_${s.state}`, style: `width: ${Math.round(s.count * 100 / total)}%` })),
                h("strong", { text: String(s.count) }))),
            d.officer ? h("div", { class: "o_axm_dash_states" }, ...d.seller_states.map((s) =>
                h("span", { class: `badge o_axm_seller_state_${s.state}`, text: `${s.label}: ${s.count}` }))) : null);

        const recent = table(_t("Latest seller orders"),
            [[_t("Order")], [_t("Date")], [_t("Customer")], d.officer ? [_t("Seller")] : null, [_t("Total"), "text-end"], [_t("Status")]].filter(Boolean),
            d.recent.map((r) => ({ id: r.id, cells: [[r.name], [r.date], [r.customer], d.officer ? [r.seller] : null,
                [this.money(r.amount), "text-end"], [r.state_label]].filter(Boolean) })),
            _t("No seller order yet."), (row) => this.open("axm.sub.order", _t("Seller Orders"), [], undefined, row.id));

        this.el.replaceChildren(h("div", { class: "o_axm_dash_inner" }, head, cards, pending,
            h("div", { class: "o_axm_dash_grid" }, topProducts, side, status), recent));
    }
}

registry.category("actions").add("axm_dashboard", AxmDashboard);
