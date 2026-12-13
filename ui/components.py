from html import escape
import json
import math
from contextlib import contextmanager
from collections.abc import Sequence
from itertools import count

import streamlit as st

from modules.market_schedule import get_us_market_schedule


TileOption = str | tuple[str, str]
_CARD_IDS = count()


def tile_selector(
    options: Sequence[TileOption],
    key: str,
    *,
    fragment: bool = False,
) -> str:
    normalized = [
        (option, option) if isinstance(option, str) else option
        for option in options
    ]
    if not normalized:
        raise ValueError("A tile selector needs at least one option.")

    values = [value for value, _ in normalized]
    if len(set(values)) != len(values):
        raise ValueError("Tile selector option values must be unique.")

    if st.session_state.get(key) not in values:
        st.session_state[key] = values[0]

    columns = st.columns(len(normalized))
    for index, (column, (value, label)) in enumerate(
        zip(columns, normalized)
    ):
        if column.button(
            label,
            key=f"{key}_tile_{index}",
            type="primary" if st.session_state[key] == value else "secondary",
            width="stretch",
        ):
            st.session_state[key] = value
            if not fragment:
                st.rerun()

    return st.session_state[key]


def section_header(title: str, eyebrow: str | None = None) -> None:
    kicker = (
        f'<div class="nova-section-kicker">{escape(eyebrow)}</div>'
        if eyebrow else ""
    )
    st.markdown(
        f'<div class="nova-section-header">{kicker}'
        f'<h3>{escape(title)}</h3></div>',
        unsafe_allow_html=True,
    )


def chip(label: str, *, kind: str = "historical", pulse: bool = False) -> None:
    if kind not in {"live", "delayed", "historical"}:
        raise ValueError("Chip kind must be live, delayed, or historical.")
    dot = '<span class="nova-chip-dot"></span>' if pulse else ""
    st.markdown(
        f'<span class="nova-chip nova-chip-{kind}">{dot}{escape(label)}</span>',
        unsafe_allow_html=True,
    )


@contextmanager
def card(title: str | None = None):
    with st.container(key=f"nova-card-{next(_CARD_IDS)}", border=True):
        if title:
            section_header(title)
        yield


def render_topbar() -> None:
    schedule = get_us_market_schedule()
    market_open = schedule.status == "OPEN"
    quote_snapshot = st.session_state.get("_watchlist_quote_snapshot", {})
    has_quotes = bool(quote_snapshot.get("quotes"))
    freshness_label = "DELAYED" if has_quotes else "HISTORICAL"
    freshness_kind = "delayed" if has_quotes else "historical"
    market_label = "MARKET OPEN" if market_open else "MARKET CLOSED"
    market_kind = "live" if market_open else "historical"
    st.markdown(
        '<header class="nova-topbar">'
        '<div class="nova-topbar-brand"><span>✦</span> NOVA</div>'
        '<div class="nova-topbar-chips">'
        f'<span class="nova-chip nova-chip-{market_kind}">'
        f'<span class="nova-chip-dot"></span><span title="Weekday-hours estimate; '
        f'holidays and special sessions may differ.">{market_label}</span></span>'
        f'<span class="nova-chip nova-chip-{freshness_kind}">'
        f'<span class="nova-chip-dot"></span>DATA {freshness_label}</span>'
        '</div></header>',
        unsafe_allow_html=True,
    )


def count_up_metric(
    label: str,
    value: float,
    *,
    prefix: str = "",
    suffix: str = "",
    decimals: int = 2,
    reduce_motion: bool = False,
) -> None:
    numeric_value = float(value)
    if not math.isfinite(numeric_value):
        raise ValueError("Count-up metrics require a finite number.")
    if decimals < 0:
        raise ValueError("Count-up metric decimals cannot be negative.")

    formatted_target = (
        f"{prefix}{numeric_value:,.{decimals}f}{suffix}"
    )
    markup = f"""
    <div class="nova-count-metric" role="status"
         aria-label="{escape(label)} {escape(formatted_target)}">
      <div class="nova-count-label">{escape(label)}</div>
      <div class="nova-count-value">{escape(prefix)}0{f".{'0' * decimals}" if decimals else ""}{escape(suffix)}</div>
    </div>
    <script>
      (() => {{
        const node = document.currentScript.previousElementSibling
          .querySelector(".nova-count-value");
        const target = {numeric_value!r};
        const prefix = {json.dumps(prefix)};
        const suffix = {json.dumps(suffix)};
        const metricKey = {json.dumps(label)};
        const decimals = {decimals};
        const format = (number) => prefix + number.toLocaleString("en-US", {{
          minimumFractionDigits: decimals,
          maximumFractionDigits: decimals
        }}) + suffix;
        const targets = window.__novaMetricTargets || (window.__novaMetricTargets = {{}});
        if (targets[metricKey] === target) {{
          node.textContent = format(target);
          return;
        }}
        targets[metricKey] = target;
        const reduceMotion = {json.dumps(reduce_motion)};
        if (reduceMotion || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {{
          node.textContent = format(target);
          return;
        }}
        const duration = 900;
        let startedAt;
        const animate = (timestamp) => {{
          startedAt ??= timestamp;
          const progress = Math.min((timestamp - startedAt) / duration, 1);
          const eased = 1 - Math.pow(1 - progress, 3);
          node.textContent = format(target * eased);
          if (progress < 1) window.requestAnimationFrame(animate);
        }};
        window.requestAnimationFrame(animate);
      }})();
    </script>
    """
    st.html(markup, unsafe_allow_javascript=True)
