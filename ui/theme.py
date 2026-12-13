import plotly.io as pio
import streamlit as st


THEME_CSS = r"""
@font-face {
    font-family: Inter;
    src: url("/app/static/fonts/Inter-Variable.ttf") format("truetype");
    font-weight: 100 900;
    font-display: swap;
}
@font-face {
    font-family: "IBM Plex Mono";
    src: url("/app/static/fonts/IBMPlexMono-Regular.ttf") format("truetype");
    font-weight: 400;
    font-display: swap;
}
@font-face {
    font-family: Rajdhani;
    src: url("/app/static/fonts/Rajdhani-Regular.ttf") format("truetype");
    font-weight: 400;
    font-display: swap;
}
:root {
    color-scheme: dark;
    --nova-bg: #060818;
    --nova-panel: #0E1030;
    --nova-panel-raised: #14123A;
    --nova-blue: #3D7BFF;
    --nova-violet: #8B5CF6;
    --nova-cyan: #38BDF8;
    --nova-accent: var(--nova-cyan);
    --nova-muted: #8A90C2;
    --nova-line: rgba(56, 189, 248, .30);
    --nova-gain: #34D399;
    --nova-loss: #F43F5E;
    --nova-text: #E6E9FF;
}
@keyframes nova-drift {
    to { background-position: 0 0, 0 0, 173px 151px, -211px -187px; }
}
@keyframes nova-pulse {
    50% { opacity: .48; }
}
@keyframes nova-marquee {
    to { transform: translateX(-50%); }
}
@keyframes nova-spin {
    to { transform: rotate(360deg); }
}
@keyframes nova-shimmer {
    to { background-position: -200% 0; }
}
@keyframes nova-page-enter {
    from { opacity: 0; transform: translateY(5px); }
    to { opacity: 1; transform: translateY(0); }
}
.stApp {
    position: relative;
    isolation: isolate;
    color: var(--nova-text);
    font-family: Inter, sans-serif;
    background:
        radial-gradient(ellipse at 78% 12%, rgba(139, 92, 246, .14), transparent 34%),
        radial-gradient(ellipse at 18% 44%, rgba(61, 123, 255, .11), transparent 40%),
        radial-gradient(circle at 17% 22%, rgba(230, 233, 255, .5) 0 .7px, transparent 1.4px),
        radial-gradient(circle at 79% 67%, rgba(230, 233, 255, .4) 0 .7px, transparent 1.4px),
        radial-gradient(circle at 46% 88%, rgba(56, 189, 248, .3) 0 .8px, transparent 1.6px),
        var(--nova-bg);
    background-size: auto, auto, 173px 151px, 211px 187px, 139px 197px, auto;
}
[data-testid="stAppViewContainer"], [data-testid="stHeader"] { background: transparent; }
[data-testid="stMainBlockContainer"] { padding-top: 1rem; padding-bottom: 2rem; }
[data-testid="stSidebar"], [data-testid="collapsedControl"],
[data-testid="stSidebarCollapsedControl"] { display: none !important; }
[data-testid="stAppViewContainer"] > .main [data-testid="stVerticalBlock"] {
    animation: nova-page-enter .25s ease-out both;
}
h1, h2, h3, h4 {
    color: var(--nova-text) !important;
    letter-spacing: .06em;
    font-family: Rajdhani, sans-serif !important;
    text-transform: uppercase;
}
[data-testid="stCaptionContainer"], .nova-muted, .nova-small { color: var(--nova-muted); }
[data-testid="stMetric"] {
    background: linear-gradient(145deg, rgba(14, 16, 48, .96), rgba(20, 18, 58, .96));
    border: 1px solid var(--nova-line);
    border-radius: 8px;
    padding: 14px 16px;
}
[data-testid="stMetricLabel"] {
    color: var(--nova-muted);
    text-transform: uppercase;
    letter-spacing: .1em;
    font-size: .68rem;
}
[data-testid="stMetricValue"] { color: var(--nova-accent); font-family: Rajdhani, sans-serif; }
[data-testid="stMetricDelta"]:has(svg[aria-label*="down"]) { color: var(--nova-loss) !important; }
[data-testid="stMetricDelta"]:has(svg[aria-label*="up"]) { color: var(--nova-gain) !important; }
.stButton button {
    border: 1px solid var(--nova-line);
    border-radius: 6px;
    color: var(--nova-text);
    background: linear-gradient(135deg, var(--nova-panel), var(--nova-panel-raised));
    font-family: "IBM Plex Mono", monospace;
    letter-spacing: .04em;
    transition: border-color .2s ease, box-shadow .2s ease, transform .2s ease;
}
.stButton button[kind="primary"] {
    color: var(--nova-bg);
    border-color: var(--nova-cyan);
    background: linear-gradient(110deg, var(--nova-cyan), #78D9FF);
}
.stButton button:hover {
    border-color: var(--nova-cyan);
    color: var(--nova-text);
    box-shadow: 0 0 14px rgba(56, 189, 248, .24);
}
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input,
[data-testid="stSelectbox"] [data-baseweb="select"] > div,
[data-testid="stDateInput"] input {
    color: var(--nova-text);
    background: var(--nova-panel);
    border-color: var(--nova-line);
}
[data-testid="stDataFrame"] {
    border: 1px solid var(--nova-line);
    font-family: "IBM Plex Mono", monospace;
}
[data-testid="stTabs"] button { color: var(--nova-muted); }
[data-testid="stTabs"] button[aria-selected="true"] {
    color: var(--nova-cyan);
    border-bottom-color: var(--nova-cyan);
}
[data-testid="stExpander"] { border-color: var(--nova-line); }
hr { border-color: rgba(56, 189, 248, .2); }
.nova-eyebrow, .nova-section-kicker {
    color: var(--nova-cyan);
    font: 600 .72rem "IBM Plex Mono", monospace;
    letter-spacing: .14em;
    text-transform: uppercase;
}
.nova-card {
    border: 1px solid var(--nova-line);
    border-radius: 10px;
    padding: 16px;
    background: linear-gradient(145deg, rgba(14, 16, 48, .96), rgba(20, 18, 58, .96));
    transition: transform .2s ease, box-shadow .2s ease, border-color .2s ease;
}
.nova-card:hover {
    transform: translateY(-2px);
    border-color: var(--nova-cyan);
    box-shadow: 0 0 18px rgba(56, 189, 248, .18);
}
[class*="st-key-nova-card-"] {
    border-color: var(--nova-line) !important;
    border-radius: 10px !important;
    background: linear-gradient(145deg, rgba(14, 16, 48, .96), rgba(20, 18, 58, .96));
    transition: transform .2s ease, box-shadow .2s ease, border-color .2s ease;
}
[class*="st-key-nova-card-"]:hover {
    transform: translateY(-2px);
    border-color: var(--nova-cyan) !important;
    box-shadow: 0 0 18px rgba(56, 189, 248, .18);
}
.nova-chip {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 9px;
    border: 1px solid currentColor;
    border-radius: 999px;
    font: 600 .62rem "IBM Plex Mono", monospace;
    letter-spacing: .06em;
    white-space: nowrap;
}
.nova-chip-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: currentColor;
    animation: nova-pulse 1.8s ease-in-out infinite;
}
.nova-chip-live { color: var(--nova-cyan); }
.nova-chip-delayed { color: #FBBF24; }
.nova-chip-historical { color: var(--nova-muted); }
.nova-topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    margin: 0 0 18px;
    padding: 9px 14px;
    border: 1px solid var(--nova-line);
    border-radius: 10px;
    background: rgba(14, 16, 48, .92);
}
.nova-topbar-brand {
    color: var(--nova-text);
    font: 700 1.1rem Rajdhani, sans-serif;
    letter-spacing: .14em;
}
.nova-topbar-brand span { color: var(--nova-cyan); }
.nova-topbar-chips { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.nova-panel, .nova-console-panel, .nova-terminal-bar, .nova-orbit-wrap,
.nova-weather-day, .nova-news-unavailable {
    border: 1px solid var(--nova-line);
    border-radius: 10px;
    background: linear-gradient(145deg, rgba(14, 16, 48, .96), rgba(20, 18, 58, .94));
}
.nova-panel { padding: 18px 20px; margin: 8px 0 22px; }
.nova-terminal-bar {
    display: flex;
    justify-content: space-between;
    gap: 12px;
    padding: 8px 12px;
    margin-bottom: 8px;
    color: var(--nova-muted);
    font: 600 .68rem "IBM Plex Mono", monospace;
}
.nova-terminal-bar strong { color: var(--nova-cyan); }
.nova-hud-strip {
    margin: 8px 0;
    padding: 8px 10px;
    color: var(--nova-cyan);
    border-block: 1px solid var(--nova-line);
    background: rgba(14, 16, 48, .6);
    font: 600 .7rem "IBM Plex Mono", monospace;
    letter-spacing: .08em;
}
.nova-status-badge {
    display: inline-block;
    padding: 2px 7px;
    border: 1px solid currentColor;
    border-radius: 999px;
    font: 600 .62rem "IBM Plex Mono", monospace;
}
.nova-status-real-time { color: var(--nova-gain); }
.nova-status-delayed { color: #FBBF24; }
.nova-status-historical { color: var(--nova-muted); }
.nova-count-metric {
    min-height: 74px;
    padding: 12px 14px;
    border: 1px solid var(--nova-line);
    border-radius: 8px;
    background: linear-gradient(145deg, rgba(14, 16, 48, .96), rgba(20, 18, 58, .96));
}
.nova-count-label { color: var(--nova-muted); font: 500 .65rem "IBM Plex Mono", monospace; }
.nova-count-value { margin-top: 6px; color: var(--nova-cyan); font: 700 1.65rem Rajdhani, sans-serif; }
.nova-headline-rail {
    overflow: hidden;
    margin: 12px 0;
    border: 1px solid var(--nova-line);
    border-radius: 8px;
    background: rgba(14, 16, 48, .9);
    white-space: nowrap;
}
.nova-headline-track { display: flex; width: max-content; animation: nova-marquee 54s linear infinite; }
.nova-ticker-item { display: inline-block; padding: 10px 20px; color: var(--nova-text); font: .72rem "IBM Plex Mono", monospace; }
.nova-ticker-item strong { color: var(--nova-cyan); margin-right: 6px; }
.nova-ticker-item[data-direction="up"] { animation: nova-gain-flash .5s ease-out; }
.nova-ticker-item[data-direction="down"] { animation: nova-loss-flash .5s ease-out; }
.nova-headline-track:hover { animation-play-state: paused; }
.nova-news-card {
    display: block;
    min-height: 88px;
    margin-bottom: 10px;
    padding: 12px 14px;
    border: 1px solid var(--nova-line);
    border-radius: 8px;
    background: linear-gradient(145deg, var(--nova-panel), var(--nova-panel-raised));
    color: var(--nova-text) !important;
    text-decoration: none !important;
}
.nova-news-card:hover { border-color: var(--nova-cyan); }
.nova-news-meta { display: block; margin-top: 7px; color: var(--nova-muted); font-size: .64rem; }
.nova-console-panel { min-height: 220px; padding: 16px; }
.nova-console-title { margin-bottom: 14px; color: var(--nova-cyan); font: .7rem "IBM Plex Mono", monospace; }
.nova-console-row { display: flex; justify-content: space-between; gap: 10px; padding: 9px 0; border-top: 1px solid var(--nova-line); font-size: .72rem; }
.nova-console-row strong { text-align: right; }
.nova-console-note { margin-top: 12px; color: var(--nova-muted); font-size: .66rem; line-height: 1.7; }
.nova-watchlist { min-height: 44px; padding: 10px 0; border-top: 1px solid var(--nova-line); overflow-wrap: anywhere; }
.nova-orbit-wrap { display: grid; min-height: 250px; place-items: center; overflow: hidden; }
.nova-reactor { display: grid; width: 210px; height: 210px; place-items: center; border: 1px solid var(--nova-blue); border-radius: 50%; background: radial-gradient(circle, rgba(61, 123, 255, .22), var(--nova-panel) 72%); }
.nova-reactor-core { color: var(--nova-cyan); font: 700 1.1rem Rajdhani, sans-serif; }
.nova-reactor-label { position: absolute; color: var(--nova-muted); font: .58rem "IBM Plex Mono", monospace; }
.nova-reactor-label.top { top: 8px; }
.nova-reactor-label.bottom { bottom: 8px; }
.nova-weather-temp, .nova-time { color: var(--nova-cyan); font: 700 2rem Rajdhani, sans-serif; }
.nova-weather-icon { color: var(--nova-cyan); font: 700 1.8rem Rajdhani, sans-serif; }
.nova-weather-day { min-height: 72px; padding: 8px 10px; font-size: .68rem; line-height: 1.6; }
.nova-weather-day strong { color: var(--nova-cyan); }
.nova-radar-display { position: relative; width: min(460px, 100%); aspect-ratio: 1; margin: 18px auto; overflow: hidden; border: 1px solid var(--nova-cyan); border-radius: 50%; background: radial-gradient(circle, transparent 0 23%, rgba(56, 189, 248, .25) 23.2%, transparent 23.6% 48%, rgba(56, 189, 248, .2) 48.2%, transparent 48.6% 73%, rgba(56, 189, 248, .18) 73.2%, transparent 73.6%), var(--nova-panel); }
.nova-radar-display::after { position: absolute; inset: 0; border-radius: 50%; background: conic-gradient(from 0deg, transparent 0 300deg, rgba(56, 189, 248, .2) 358deg, transparent 360deg); content: ""; animation: nova-spin 8s linear infinite; }
.nova-radar-crosshair { position: absolute; inset: 10%; border: 1px dashed var(--nova-line); border-radius: 50%; }
.nova-radar-point { position: absolute; z-index: 1; display: grid; width: 40px; height: 40px; place-items: center; transform: translate(-50%, -50%); border: 1px solid var(--nova-cyan); border-radius: 50%; background: var(--nova-panel); font: .55rem "IBM Plex Mono", monospace; }
.nova-skeleton { height: 14px; margin: 9px 0; border-radius: 5px; background: linear-gradient(90deg, var(--nova-panel) 25%, #222956 50%, var(--nova-panel) 75%); background-size: 200% 100%; animation: nova-shimmer 1.4s linear infinite; }
.nova-section-header { margin: 16px 0 8px; padding-bottom: 6px; border-bottom: 1px solid var(--nova-line); }
@keyframes nova-gain-flash { 50% { color: var(--nova-gain); } }
@keyframes nova-loss-flash { 50% { color: var(--nova-loss); } }
@media (max-width: 760px) {
    .nova-topbar { align-items: flex-start; flex-direction: column; }
    .nova-topbar-chips { justify-content: flex-start; }
    .nova-terminal-bar { flex-wrap: wrap; }
}
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
        animation-duration: .01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: .01ms !important;
        scroll-behavior: auto !important;
    }
    .nova-headline-rail { overflow-x: auto; }
}
"""


def configure_plotly_theme() -> None:
    pio.templates["nova"] = {
        "layout": {
            "paper_bgcolor": "#060818",
            "plot_bgcolor": "#0E1030",
            "font": {"color": "#E6E9FF", "family": "IBM Plex Mono, monospace"},
            "colorway": ["#38BDF8", "#3D7BFF", "#8B5CF6", "#A78BFA"],
            "xaxis": {
                "gridcolor": "rgba(138, 144, 194, .16)",
                "zerolinecolor": "rgba(138, 144, 194, .24)",
            },
            "yaxis": {
                "gridcolor": "rgba(138, 144, 194, .16)",
                "zerolinecolor": "rgba(138, 144, 194, .24)",
            },
        }
    }
    pio.templates.default = "nova"


def apply_theme(reduce_motion: bool = False) -> None:
    configure_plotly_theme()
    css = THEME_CSS
    if reduce_motion:
        css += (
            "\n*,*::before,*::after{animation-duration:.01ms!important;"
            "animation-iteration-count:1!important;transition-duration:.01ms!important;"
            "scroll-behavior:auto!important}"
        )
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
