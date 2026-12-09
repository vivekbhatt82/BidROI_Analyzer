"""Charts based only on deterministic finance-engine results."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st


PALETTE = ["#087f78", "#2f668d", "#d89a35", "#ad4650", "#8294a8", "#6c5e9b", "#4e927b", "#bb7250"]


def _number(value: Any) -> float:
    return float(value if value is not None else Decimal("0"))


def _donut(data: list[dict[str, Any]], *, title: str, currency: str) -> alt.Chart:
    frame = pd.DataFrame(data)
    return (
        alt.Chart(frame)
        .mark_arc(innerRadius=62, outerRadius=108, stroke="white", strokeWidth=2)
        .encode(
            theta=alt.Theta("Amount:Q", stack=True),
            color=alt.Color("Category:N", scale=alt.Scale(range=PALETTE), legend=alt.Legend(title=None)),
            tooltip=[alt.Tooltip("Category:N"), alt.Tooltip("Amount:Q", format=",.2f", title=f"Amount ({currency})")],
        )
        .properties(title=title, height=270)
    )


def render_financial_charts(summary: dict[str, Any], currency: str) -> None:
    """Render the chart set only from available engine outputs."""
    st.markdown("#### Financial dashboard")
    cost_data = summary.get("cost_build_up")
    cost_tab, category_tab, return_tab, flow_tab = st.tabs(
        ["Cost mix", "Cost categories", "Revenue & returns", "Cash flow"]
    )
    with cost_tab:
        if not cost_data:
            st.info("Cost mix charts are available when a project uses the detailed cost build-up.")
        else:
            capex = _number(cost_data["capex_costs"])
            opex = _number(cost_data["opex_costs"])
            direct = _number(cost_data["direct_costs"])
            indirect = _number(cost_data["indirect_costs"])
            if capex + opex == 0 and direct + indirect == 0:
                st.info("No approved cost items are available to chart.")
            else:
                left, right = st.columns(2, gap="large")
                if capex + opex:
                    with left:
                        st.altair_chart(_donut([
                            {"Category": "CAPEX", "Amount": capex},
                            {"Category": "OPEX", "Amount": opex},
                        ], title="Approved CAPEX vs OPEX", currency=currency), width="stretch")
                else:
                    left.info("No approved CAPEX/OPEX classification is available.")
                if direct + indirect:
                    with right:
                        st.altair_chart(_donut([
                            {"Category": "Direct", "Amount": direct},
                            {"Category": "Indirect", "Amount": indirect},
                        ], title="Approved direct vs indirect cost", currency=currency), width="stretch")
                else:
                    right.info("No approved direct/indirect classification is available.")
            st.caption(f"Charts include approved cost items only. Amounts are in {currency}; recoverable GST is excluded from cost totals.")
    with category_tab:
        if not cost_data:
            st.info("Cost category totals are unavailable for the legacy cost-entry mode.")
        else:
            category_totals: dict[str, float] = {}
            for item in cost_data["items"]:
                amount = item.get("calculated_total")
                if amount is not None and amount != 0:
                    category = str(item.get("category") or "Uncategorized")
                    category_totals[category] = category_totals.get(category, 0.0) + _number(amount)
            if not category_totals:
                st.info("No approved cost category amounts are available to chart.")
            else:
                frame = pd.DataFrame([{"Category": key, "Amount": value} for key, value in category_totals.items()])
                chart = alt.Chart(frame).mark_bar(cornerRadiusEnd=4, color="#087f78").encode(
                    x=alt.X("Amount:Q", title=f"Approved cost ({currency})", axis=alt.Axis(format="~s")),
                    y=alt.Y("Category:N", sort="-x", title=None),
                    tooltip=["Category:N", alt.Tooltip("Amount:Q", format=",.2f", title=currency)],
                ).properties(height=max(240, 36 * len(frame)), title="Approved cost by category")
                st.altair_chart(chart, width="stretch")
                st.caption(f"Category total: {currency} {sum(category_totals.values()):,.2f} · approved cost lines only.")
    with return_tab:
        revenue = _number(summary["recognized_revenue"])
        total_cost = _number(summary["total_project_cost"])
        gross = _number(summary["gross_contribution"])
        net = _number(summary["net_contribution"])
        frame = pd.DataFrame([
            {"Measure": "Recognized revenue", "Amount": revenue},
            {"Measure": "Total project cost", "Amount": total_cost},
            {"Measure": "Gross contribution", "Amount": gross},
            {"Measure": "Net contribution", "Amount": net},
        ])
        chart = alt.Chart(frame).mark_bar(cornerRadiusEnd=4).encode(
            x=alt.X("Measure:N", title=None, axis=alt.Axis(labelAngle=-18)),
            y=alt.Y("Amount:Q", title=f"Amount ({currency})", axis=alt.Axis(format="~s")),
            color=alt.Color("Measure:N", scale=alt.Scale(domain=list(frame["Measure"]), range=["#2f668d", "#8294a8", "#087f78", "#d89a35"]), legend=None),
            tooltip=["Measure:N", alt.Tooltip("Amount:Q", format=",.2f", title=currency)],
        ).properties(height=300, title="Revenue, cost and contribution")
        st.altair_chart(chart, width="stretch")
        margin_frame = pd.DataFrame([
            {"Margin": "Gross margin", "Percent": None if summary["gross_margin_percent"] is None else _number(summary["gross_margin_percent"])},
            {"Margin": "Net margin", "Percent": None if summary["net_margin_percent"] is None else _number(summary["net_margin_percent"])},
        ]).dropna()
        if margin_frame.empty:
            st.info("Margin visualization is unavailable because forecast revenue is zero or missing.")
        else:
            margin_chart = alt.Chart(margin_frame).mark_bar(cornerRadiusEnd=4, color="#087f78").encode(
                x=alt.X("Percent:Q", title="Margin (%)", axis=alt.Axis(format=".1f")),
                y=alt.Y("Margin:N", title=None),
                tooltip=["Margin:N", alt.Tooltip("Percent:Q", format=".2f", title="Percent")],
            ).properties(height=110, title="Project margins")
            st.altair_chart(margin_chart, width="stretch")
    with flow_tab:
        cash_rows = summary.get("monthly_cash_flows") or []
        if not cash_rows:
            st.info("No monthly cash-flow data is available to chart.")
        else:
            frame = pd.DataFrame([{
                "Period": row["period"],
                "Customer collections": _number(row["customer_collections"]),
                "Project cash outflows": _number(row["project_cash_outflows"]),
                "Cumulative cash flow": _number(row["cumulative_cash_flow"]),
            } for row in cash_rows])
            cash_long = frame.melt(
                id_vars=["Period"], value_vars=["Customer collections", "Project cash outflows"],
                var_name="Cash movement", value_name="Amount",
            )
            bars = alt.Chart(cash_long).mark_bar().encode(
                x=alt.X("Period:N", sort=None, title=None, axis=alt.Axis(labelAngle=-25)),
                xOffset="Cash movement:N",
                y=alt.Y("Amount:Q", title=f"Monthly amount ({currency})", axis=alt.Axis(format="~s")),
                color=alt.Color("Cash movement:N", scale=alt.Scale(domain=["Customer collections", "Project cash outflows"], range=["#087f78", "#d89a35"]), legend=alt.Legend(orient="bottom")),
                tooltip=["Period:N", "Cash movement:N", alt.Tooltip("Amount:Q", format=",.2f", title=currency)],
            ).properties(height=290, title="Monthly customer collections and project outflows")
            line = alt.Chart(frame).mark_line(point=True, color="#2f668d", strokeWidth=3).encode(
                x=alt.X("Period:N", sort=None, title=None, axis=alt.Axis(labelAngle=-25)),
                y=alt.Y("Cumulative cash flow:Q", title=f"Cumulative cash flow ({currency})", axis=alt.Axis(format="~s")),
                tooltip=["Period:N", alt.Tooltip("Cumulative cash flow:Q", format=",.2f", title=currency)],
            ).properties(height=260, title="Cumulative cash flow")
            st.altair_chart(bars, width="stretch")
            st.altair_chart(line, width="stretch")
            st.caption("Cash-flow plots use the exact monthly results from the deterministic finance engine.")
