from collections.abc import Sequence

import streamlit as st


TileOption = str | tuple[str, str]


def tile_selector(options: Sequence[TileOption], key: str) -> str:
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
            use_container_width=True,
        ):
            st.session_state[key] = value
            st.rerun()

    return st.session_state[key]
