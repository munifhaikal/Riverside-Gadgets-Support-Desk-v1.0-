"""Pure Apache ECharts option builders and DataFrame aggregation helpers."""

import pandas as pd
import streamlit as st


def count_frame(
    items: list[str], label_col: str, order_labels: list[str] | None = None
) -> pd.DataFrame:
    """Count occurrences into a DataFrame suitable for ECharts dataset.source."""
    counts: dict[str, int] = {}
    for label in order_labels or []:
        counts[label] = 0
    for item in items:
        counts[item] = counts.get(item, 0) + 1
    rows = [{label_col: str(k), "Count": v} for k, v in counts.items()]
    if not order_labels:
        rows.sort(key=lambda r: r["Count"], reverse=True)
    return pd.DataFrame(rows)


def build_donut_option(
    df: pd.DataFrame, label_col: str, value_col: str = "Count"
) -> dict:
    """Build an ECharts donut pie spec bound to a DataFrame dataset."""
    return {
        "tooltip": {"trigger": "item"},
        "legend": {"bottom": 0},
        "dataset": {"source": df},
        "series": [
            {
                "type": "pie",
                "radius": ["44%", "70%"],
                "center": ["50%", "44%"],
                "itemStyle": {"borderRadius": 6},
                "label": {"formatter": "{b}: {c} ({d}%)"},
                "encode": {"itemName": label_col, "value": value_col},
            }
        ],
    }


def build_bar_option(
    df: pd.DataFrame,
    category_col: str,
    value_col: str = "Count",
    horizontal: bool = False,
) -> dict:
    """Build a vertical or horizontal ECharts bar spec bound to a DataFrame dataset."""
    plot_df = df.copy()
    plot_df[category_col] = plot_df[category_col].astype(str)
    if horizontal:
        plot_df = plot_df.iloc[::-1].reset_index(drop=True)
        return {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "grid": {
                "left": 12,
                "right": 24,
                "top": 14,
                "bottom": 12,
                "containLabel": True,
            },
            "dataset": {"source": plot_df},
            "xAxis": {"type": "value", "minInterval": 1},
            "yAxis": {"type": "category"},
            "series": [
                {
                    "type": "bar",
                    "encode": {"x": value_col, "y": category_col},
                    "itemStyle": {"borderRadius": [0, 6, 6, 0]},
                }
            ],
        }
    return {
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "grid": {
            "left": 12,
            "right": 16,
            "top": 18,
            "bottom": 12,
            "containLabel": True,
        },
        "dataset": {"source": plot_df},
        "xAxis": {"type": "category"},
        "yAxis": {"type": "value", "minInterval": 1},
        "series": [
            {
                "type": "bar",
                "encode": {"x": category_col, "y": value_col},
                "itemStyle": {"borderRadius": [6, 6, 0, 0]},
            }
        ],
    }


def build_stacked_completion_option(
    df: pd.DataFrame, x_col: str = "Bucket"
) -> dict:
    """Build a stacked bar chart comparing Auto-completed, Staff Resolved, and Pending."""
    plot_df = df.copy()
    plot_df[x_col] = plot_df[x_col].astype(str)
    series_names = ["Auto-completed", "Staff Resolved", "Pending"]
    return {
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "legend": {"bottom": 0},
        "grid": {
            "left": 12,
            "right": 16,
            "top": 18,
            "bottom": 36,
            "containLabel": True,
        },
        "dataset": {"source": plot_df},
        "xAxis": {"type": "category"},
        "yAxis": {"type": "value", "minInterval": 1},
        "series": [
            {
                "name": name,
                "type": "bar",
                "stack": "total",
                "encode": {"x": x_col, "y": name},
            }
            for name in series_names
        ],
    }


def render_chart_card(
    title: str, option: dict, alt: str, key: str, height: int = 290
) -> None:
    """Render an ECharts visual inside a bordered Streamlit card container."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        st.echarts_chart(option, height=height, alt=alt, key=key)
