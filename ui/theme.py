import plotly.io as pio
import streamlit as st

THEME_CSS = r"""@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600;700&family=Rajdhani:wght@500;600;700&display=swap');
:root {
    --nova-cyan: #38BDF8;
    --nova-blue: #3D7BFF;
    --nova-violet: #8B5CF6;
    --nova-muted: #8A90C2;
    --nova-line: rgba(61, 123, 255, .28);
    --nova-panel: rgba(20, 18, 58, .9);
}
[data-testid="stButton"] button[kind="primary"] {
    color: #060818;
    background: linear-gradient(110deg, #38BDF8, #8B5CF6);
    border-color: #E6E9FF;
    box-shadow: 0 0 18px rgba(56, 189, 248, .25);
}
.stApp {
    position: relative;
    isolation: isolate;
    background:
        radial-gradient(ellipse at 50% 42%, rgba(61, 123, 255, .19), transparent 39%),
        radial-gradient(ellipse at 50% 42%, rgba(20, 18, 58, .04), #060818 77%),
        linear-gradient(rgba(61, 123, 255, .025) 1px, transparent 1px),
        linear-gradient(90deg, rgba(61, 123, 255, .025) 1px, transparent 1px),
        #060818;
    background-size: auto, auto, 36px 36px, 36px 36px, auto;
    color: #E6E9FF;
    font-family: 'IBM Plex Mono', monospace;
}
.stApp [data-testid="stAppViewContainer"], .stApp > header {
    position: relative;
    z-index: 1;
}
.stApp::before, .stApp::after {
    position: fixed;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    content: "";
}
.stApp::before {
    opacity: .5;
    background:
        radial-gradient(circle at 50% 43%, transparent 0 17.8%, rgba(56, 189, 248, .36) 18%, rgba(56, 189, 248, .08) 18.2%, transparent 18.55%),
        radial-gradient(circle at 50% 43%, transparent 0 21.3%, rgba(138, 144, 194, .24) 21.45%, transparent 21.7% 24.7%, rgba(61, 123, 255, .22) 24.85%, transparent 25.05%),
        repeating-conic-gradient(from 2deg at 50% 43%, transparent 0 8deg, rgba(56, 189, 248, .13) 8.15deg 8.35deg, transparent 8.5deg 16deg),
        radial-gradient(circle at 13% 24%, #38BDF8 0 1px, transparent 2px),
        radial-gradient(circle at 77% 63%, #38BDF8 0 1px, transparent 2px),
        radial-gradient(circle at 44% 82%, #8B5CF6 0 1px, transparent 2px),
        linear-gradient(115deg, transparent 47%, rgba(61, 123, 255, .045) 48%, transparent 49%);
    background-size: auto, auto, auto, 173px 151px, 211px 187px, 139px 197px, 100% 100%;
    animation: nova-drift 32s linear infinite;
}
.stApp::after {
    opacity: .2;
    background:
        repeating-linear-gradient(0deg, transparent 0 5px, rgba(61, 123, 255, .025) 6px, transparent 7px),
        linear-gradient(90deg, transparent 4%, var(--nova-blue) 13%, var(--nova-violet) 87%, transparent 96%);
    background-size: auto, 100% 2px;
    background-position: 0 0, 0 100%;
    background-repeat: repeat, no-repeat;
}
[data-testid="stSidebar"], [data-testid="collapsedControl"],
[data-testid="stSidebarCollapsedControl"] {
    display: none !important;
}
h1, h2, h3, h4 {
    color: #E6E9FF !important;
    letter-spacing: .07em;
    font-family: 'Rajdhani', sans-serif !important;
    text-transform: uppercase;
    text-shadow: 0 0 18px rgba(61, 123, 255, .14);
}
[data-testid="stCaptionContainer"] {
    color: var(--nova-muted);
}
div[data-testid="stMetric"] {
    background: linear-gradient(145deg, rgba(20, 18, 58, .94), rgba(20, 18, 58, .97));
    border: 1px solid var(--nova-line);
    border-radius: 2px;
    padding: 14px 16px;
    box-shadow: inset 0 1px 0 rgba(56, 189, 248, .05), 0 0 16px rgba(61, 123, 255, .035);
}
[data-testid="stMetricLabel"] {
    color: #8A90C2;
    text-transform: uppercase;
    letter-spacing: .13em;
    font-size: .68rem;
}
[data-testid="stMetricValue"] {
    color: var(--nova-cyan);
    font-family: 'Rajdhani', sans-serif;
}
.stButton button {
    background: linear-gradient(110deg, #0E1030, #14123A);
    color: #E6E9FF;
    border: 1px solid #3D7BFF;
    border-radius: 1px;
    letter-spacing: .10em;
    font-family: 'IBM Plex Mono', monospace;
    box-shadow: inset 0 0 14px rgba(61, 123, 255, .04);
}
.stButton button:hover {
    background: #14123A;
    border-color: var(--nova-cyan);
    color: white;
    box-shadow: 0 0 18px rgba(61, 123, 255, .2);
}
[data-testid="stDataFrame"] {
    border: 1px solid var(--nova-line);
}
div[data-testid="stAlert"] {
    border-radius: 1px;
}
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input {
    background: #0E1030;
    border-color: var(--nova-line);
    color: #E6E9FF;
}
[data-testid="stSelectbox"] [data-baseweb="select"] > div {
    background: #0E1030;
    border-color: var(--nova-line);
}
[data-testid="stTabs"] button {
    color: var(--nova-muted);
}
[data-testid="stTabs"] button[aria-selected="true"] {
    color: var(--nova-cyan);
    border-bottom-color: var(--nova-cyan);
}
[data-testid="stExpander"] {
    border-color: var(--nova-line);
    border-radius: 1px;
}
hr {
    border-color: rgba(61, 123, 255, .2);
}
.nova-eyebrow {
    color: var(--nova-cyan);
    font-size: .76rem;
    letter-spacing: .18em;
    text-transform: uppercase;
}
.nova-panel {
    border: 1px solid var(--nova-line);
    border-left: 3px solid var(--nova-cyan);
    padding: 18px 20px;
    background: linear-gradient(110deg, rgba(20, 18, 58, .92), rgba(20, 18, 58, .86));
    margin: 8px 0 22px;
    box-shadow: inset 0 0 32px rgba(61, 123, 255, .025);
}
.nova-hud-strip {
    color: var(--nova-cyan);
    font: 600 .72rem 'IBM Plex Mono', monospace;
    letter-spacing: .11em;
    padding: 7px 10px;
    border-top: 1px solid var(--nova-line);
    border-bottom: 1px solid var(--nova-line);
    background: rgba(20, 18, 58, .55);
}
.nova-time {
    color: var(--nova-cyan);
    font: 700 2.2rem 'Rajdhani', sans-serif;
    line-height: 1.05;
}
.nova-weather-temp {
    color: #E6E9FF;
    font: 700 2rem 'Rajdhani', sans-serif;
}
.nova-weather-icon {
    display: inline-block;
    margin-right: 8px;
    color: #38BDF8;
    font: 700 1.8rem 'Rajdhani', sans-serif;
}
.nova-weather-day {
    min-height: 72px;
    padding: 8px 10px;
    border: 1px solid rgba(61, 123, 255, .22);
    background: rgba(14, 16, 48, .82);
    color: #E6E9FF;
    font-size: .68rem;
    line-height: 1.6;
}
.nova-weather-day strong { color: #38BDF8; }
.nova-status-badge {
    display: inline-block;
    padding: 2px 7px;
    border: 1px solid currentColor;
    border-radius: 2px;
    font: 600 .62rem 'IBM Plex Mono', monospace;
    letter-spacing: .08em;
    vertical-align: middle;
}
.nova-status-real-time { color: #34D399; }
.nova-status-delayed { color: #FBBF24; }
.nova-status-historical { color: #8A90C2; }
.nova-count-metric {
    min-height: 74px;
    padding: 12px 14px;
    border: 1px solid var(--nova-line);
    border-radius: 2px;
    background: linear-gradient(145deg, rgba(20, 18, 58, .94), rgba(20, 18, 58, .97));
}
.nova-count-label {
    color: #8A90C2;
    font: 500 .65rem 'IBM Plex Mono', monospace;
    letter-spacing: .09em;
    text-transform: uppercase;
}
.nova-count-value {
    margin-top: 6px;
    color: #38BDF8;
    font: 700 1.65rem 'Rajdhani', sans-serif;
    line-height: 1.1;
}
.nova-orbit-wrap {
    display: grid;
    place-items: center;
    min-height: 250px;
    overflow: hidden;
    border: 1px solid var(--nova-line);
    background: radial-gradient(circle, rgba(61, 123, 255, .10), rgba(20, 18, 58, .5) 52%, transparent 72%);
}
.nova-reactor {
    position: relative;
    display: grid;
    place-items: center;
    width: 220px;
    height: 220px;
    border: 1px solid rgba(61, 123, 255, .55);
    border-radius: 50%;
    background: repeating-conic-gradient(from 4deg, rgba(61, 123, 255, .72) 0 1deg, transparent 1deg 12deg);
    box-shadow: 0 0 30px rgba(61, 123, 255, .18), inset 0 0 25px rgba(61, 123, 255, .1);
    animation: nova-spin 36s linear infinite;
}
.nova-reactor::before, .nova-reactor::after {
    position: absolute;
    content: "";
    border: 1px solid rgba(61, 123, 255, .55);
    border-radius: 50%;
}
.nova-reactor::before {
    inset: 15px;
    border-style: dashed;
    animation: nova-spin 22s linear infinite reverse;
}
.nova-reactor::after {
    inset: 38px;
    border-width: 3px;
    box-shadow: 0 0 24px rgba(61, 123, 255, .28), inset 0 0 20px rgba(61, 123, 255, .16);
}
.nova-reactor-core {
    z-index: 1;
    display: grid;
    place-items: center;
    width: 92px;
    height: 92px;
    border: 1px solid var(--nova-cyan);
    border-radius: 50%;
    color: #E6E9FF;
    background: radial-gradient(circle, rgba(61, 123, 255, .5), rgba(20, 18, 58, .95) 72%);
    font: 700 1rem 'Rajdhani', sans-serif;
    letter-spacing: .14em;
    text-shadow: 0 0 14px var(--nova-cyan);
    animation: nova-pulse 3s ease-in-out infinite;
}
.nova-reactor-label {
    position: absolute;
    color: var(--nova-cyan);
    font: 600 .58rem 'IBM Plex Mono', monospace;
    letter-spacing: .12em;
    animation: nova-counter-spin 36s linear infinite;
}
.nova-reactor-label.top { top: 8px; }
.nova-reactor-label.bottom { bottom: 8px; }
.nova-node {
    min-height: 120px;
    padding: 16px;
    border-left: 2px solid var(--nova-cyan);
    background: linear-gradient(90deg, rgba(20, 18, 58, .8), transparent);
    color: #E6E9FF;
    font-size: .78rem;
    line-height: 1.8;
}
.nova-node strong {
    color: var(--nova-cyan);
    font-size: .68rem;
    letter-spacing: .12em;
}
.nova-terminal-bar {
    display: flex;
    justify-content: space-between;
    gap: 12px;
    padding: 8px 12px;
    border: 1px solid var(--nova-line);
    border-bottom: 0;
    color: var(--nova-muted);
    background: rgba(20, 18, 58, .72);
    font-size: .68rem;
    letter-spacing: .12em;
    text-transform: uppercase;
}
.nova-terminal-bar strong {
    color: var(--nova-cyan);
    font-weight: 600;
}
.nova-headline-rail {
    overflow: hidden;
    margin: 12px 0;
    border: 1px solid var(--nova-line);
    background: rgba(20, 18, 58, .88);
    color: #E6E9FF;
    white-space: nowrap;
}
.nova-headline-track {
    display: flex;
    width: max-content;
    animation: nova-marquee 54s linear infinite;
}
.nova-headline-track span {
    display: inline-block;
    padding: 10px 24px;
    color: var(--nova-cyan);
    font-size: .72rem;
    letter-spacing: .08em;
}
.nova-ticker-item {
    display: inline-block;
    padding: 10px 20px;
    color: #E6E9FF;
    font-size: .72rem;
    letter-spacing: .04em;
}
.nova-ticker-item strong {
    color: #38BDF8;
    margin-right: 6px;
}
.nova-headline-track:hover {
    animation-play-state: paused;
}
.nova-news-card {
    display: block;
    min-height: 88px;
    margin: 0 0 10px;
    padding: 12px 14px;
    border: 1px solid rgba(61, 123, 255, .28);
    border-radius: 8px;
    background: linear-gradient(145deg, #0E1030, #14123A);
    color: #E6E9FF !important;
    font-size: .76rem;
    line-height: 1.55;
    text-decoration: none !important;
}
.nova-news-card:hover {
    border-color: #8B5CF6;
    box-shadow: 0 0 16px rgba(139, 92, 246, .22);
}
.nova-news-meta {
    display: block;
    margin-top: 7px;
    color: #8A90C2;
    font-size: .64rem;
    letter-spacing: .04em;
    text-transform: uppercase;
}
.nova-news-unavailable {
    padding: 16px 18px;
    border: 1px solid transparent;
    border-radius: 8px;
    background:
        linear-gradient(145deg, #0E1030, #14123A) padding-box,
        linear-gradient(120deg, #3D7BFF, #8B5CF6) border-box;
    color: #E6E9FF;
    line-height: 1.7;
}
.nova-news-unavailable strong { color: #38BDF8; }
.nova-news-unavailable span { color: #8A90C2; }
.nova-spectrum {
    display: flex;
    align-items: center;
    gap: 3px;
    height: 34px;
    padding: 0 10px;
    border-left: 1px solid var(--nova-line);
}
.nova-spectrum span {
    width: 3px;
    height: 5px;
    background: var(--nova-cyan);
    box-shadow: 0 0 8px rgba(61, 123, 255, .45);
    animation: nova-spectrum 1.1s ease-in-out infinite;
}
.nova-spectrum span:nth-child(3n) { animation-delay: -.35s; }
.nova-spectrum span:nth-child(2n) { animation-delay: -.7s; }
.nova-command-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    margin: 0 0 10px;
    padding: 10px 14px;
    border: 1px solid var(--nova-line);
    background: linear-gradient(110deg, rgba(20, 18, 58, .95), rgba(20, 18, 58, .95));
}
.nova-command-brand {
    color: #E6E9FF;
    font: 700 1.05rem 'Rajdhani', sans-serif;
    letter-spacing: .16em;
}
.nova-command-brand span {
    color: var(--nova-cyan);
}
.nova-nav-label {
    margin: 5px 0 7px;
    color: var(--nova-muted);
    font-size: .62rem;
    letter-spacing: .15em;
}
.nova-radar-display {
    position: relative;
    width: min(460px, 100%);
    aspect-ratio: 1;
    margin: 18px auto;
    overflow: hidden;
    border: 1px solid rgba(56, 189, 248, .55);
    border-radius: 50%;
    background:
        radial-gradient(circle, transparent 0 23%, rgba(56, 189, 248, .45) 23.2%, transparent 23.6% 48%, rgba(56, 189, 248, .4) 48.2%, transparent 48.6% 73%, rgba(56, 189, 248, .35) 73.2%, transparent 73.6%),
        linear-gradient(90deg, transparent 49.8%, rgba(56, 189, 248, .28) 50%, transparent 50.2%),
        linear-gradient(transparent 49.8%, rgba(56, 189, 248, .28) 50%, transparent 50.2%),
        radial-gradient(circle, rgba(20, 18, 58, .95), rgba(20, 18, 58, .96));
    box-shadow: inset 0 0 32px rgba(56, 189, 248, .12), 0 0 24px rgba(56, 189, 248, .08);
}
.nova-radar-display::after {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    background: conic-gradient(from 0deg, transparent 0 300deg, rgba(56, 189, 248, .02) 330deg, rgba(56, 189, 248, .22) 358deg, transparent 360deg);
    content: "";
    animation: nova-spin 8s linear infinite;
}
.nova-radar-crosshair {
    position: absolute;
    inset: 10%;
    z-index: 1;
    border: 1px dashed rgba(56, 189, 248, .14);
    border-radius: 50%;
    pointer-events: none;
}
.nova-radar-point {
    position: absolute;
    z-index: 2;
    display: grid;
    width: 40px;
    height: 40px;
    place-items: center;
    transform: translate(-50%, -50%);
    border: 1px solid #38BDF8;
    border-radius: 50%;
    color: #E6E9FF;
    background: rgba(20, 18, 58, .9);
    box-shadow: 0 0 16px rgba(56, 189, 248, .7);
    font: 600 .55rem 'IBM Plex Mono', monospace;
    animation: nova-pulse 2.8s ease-in-out infinite;
}
.nova-console-panel {
    min-height: 250px;
    padding: 16px;
    border: 1px solid var(--nova-line);
    background: linear-gradient(150deg, rgba(20, 18, 58, .94), rgba(20, 18, 58, .92));
    box-shadow: inset 0 0 24px rgba(61, 123, 255, .025);
}
.nova-console-title {
    margin-bottom: 14px;
    color: var(--nova-cyan);
    font-size: .7rem;
    letter-spacing: .14em;
    text-transform: uppercase;
}
.nova-console-row {
    display: flex;
    justify-content: space-between;
    gap: 10px;
    padding: 9px 0;
    border-top: 1px solid rgba(61, 123, 255, .12);
    color: #E6E9FF;
    font-size: .72rem;
}
.nova-console-row strong {
    color: #E6E9FF;
    font-weight: 500;
    text-align: right;
}
.nova-console-note {
    margin-top: 12px;
    color: var(--nova-muted);
    font-size: .66rem;
    line-height: 1.7;
}
.nova-watchlist {
    min-height: 54px;
    padding: 10px 0;
    border-top: 1px solid rgba(61, 123, 255, .12);
    color: #E6E9FF;
    font-size: .72rem;
    line-height: 1.8;
    overflow-wrap: anywhere;
}
.nova-orbit-wrap {
    min-height: 250px;
}
@media (max-width: 760px) {
    .nova-console-panel {
        min-height: 0;
    }
    .nova-terminal-bar {
        flex-wrap: wrap;
    }
    .nova-reactor {
        width: 190px;
        height: 190px;
    }
}
@keyframes nova-spin {
    to { transform: rotate(360deg); }
}
@keyframes nova-counter-spin {
    to { transform: rotate(-360deg); }
}
@keyframes nova-drift {
    to {
        background-position:
            0 0, 0 0, 0 0,
            173px 151px, -211px -187px, 139px -197px, 0 0;
    }
}
@keyframes nova-pulse {
    50% { box-shadow: 0 0 30px rgba(61, 123, 255, .58), inset 0 0 22px rgba(61, 123, 255, .28); }
}
@keyframes nova-marquee {
    to { transform: translateX(-50%); }
}
@keyframes nova-spectrum {
    0%, 100% { height: 5px; opacity: .48; }
    50% { height: 28px; opacity: 1; }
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
.nova-small {
    color: var(--nova-muted);
    font-size: .72rem;
    letter-spacing: .06em;
    text-transform: uppercase;
}
.st-key-portfolio-dashboard {
    --portfolio-blue: #3D7BFF;
    padding: 18px;
    border: 1px solid rgba(61, 123, 255, .34);
    background:
        radial-gradient(ellipse at 100% 0%, rgba(139, 92, 246, .15), transparent 38%),
        linear-gradient(145deg, rgba(20, 18, 58, .9), rgba(20, 18, 58, .9));
    box-shadow: inset 0 0 32px rgba(61, 123, 255, .035), 0 0 24px rgba(61, 123, 255, .04);
}
.st-key-portfolio-dashboard h1,
.st-key-portfolio-dashboard h2,
.st-key-portfolio-dashboard h3 {
    color: #E6E9FF !important;
    text-shadow: 0 0 18px rgba(139, 92, 246, .2);
}
.st-key-portfolio-dashboard .nova-eyebrow,
.st-key-portfolio-dashboard [data-testid="stMetricValue"] {
    color: var(--portfolio-blue);
}
.st-key-portfolio-dashboard [data-testid="stMetric"] {
    border-color: rgba(139, 92, 246, .34);
    background: linear-gradient(145deg, rgba(20, 18, 58, .96), rgba(20, 18, 58, .96));
    box-shadow: inset 0 1px 0 rgba(139, 92, 246, .07), 0 0 16px rgba(61, 123, 255, .04);
}
.st-key-portfolio-dashboard [data-testid="stMetricLabel"] {
    color: #8A90C2;
}
.st-key-portfolio-dashboard [data-testid="stDataFrame"] {
    border-color: rgba(61, 123, 255, .32);
}

:root {
    color-scheme: dark;
    --nova-bg: #060818;
    --nova-panel: #0E1030;
    --nova-panel-raised: #14123A;
    --nova-blue: #3D7BFF;
    --nova-violet: #8B5CF6;
    --nova-cyan: #38BDF8;
    --nova-muted: #8A90C2;
    --nova-line: rgba(61, 123, 255, .34);
}
.stApp {
    background:
        radial-gradient(ellipse at 78% 12%, rgba(139, 92, 246, .14), transparent 34%),
        radial-gradient(ellipse at 18% 44%, rgba(61, 123, 255, .11), transparent 40%),
        radial-gradient(circle at 17% 22%, rgba(230, 233, 255, .55) 0 .7px, transparent 1.4px),
        radial-gradient(circle at 79% 67%, rgba(230, 233, 255, .42) 0 .7px, transparent 1.4px),
        radial-gradient(circle at 46% 88%, rgba(56, 189, 248, .35) 0 .8px, transparent 1.6px),
        #060818 !important;
    background-size: auto, auto, 173px 151px, 211px 187px, 139px 197px, auto;
    color: #E6E9FF;
}
h1, h2, h3, h4 { color: #E6E9FF !important; }
[data-testid="stAppViewContainer"], [data-testid="stHeader"] { background: transparent; }
[data-testid="stMetric"], .nova-console-panel, .nova-panel,
.nova-terminal-bar, .nova-headline-rail, .nova-orbit-wrap,
.st-key-portfolio-dashboard {
    border-color: transparent !important;
    background-image:
        linear-gradient(145deg, rgba(14, 16, 48, .96), rgba(20, 18, 58, .96)),
        linear-gradient(120deg, #3D7BFF, #8B5CF6);
    background-origin: border-box;
    background-clip: padding-box, border-box;
    box-shadow: 0 0 18px rgba(61, 123, 255, .09);
}
[data-testid="stMetricLabel"], .nova-muted, .nova-small,
[data-testid="stCaptionContainer"] { color: #8A90C2; }
[data-testid="stMetricValue"] { color: #38BDF8; }
[data-testid="stMetricDelta"] { color: #34D399; }
[data-testid="stMetricDelta"]:has(svg[aria-label*="down"]) { color: #F43F5E !important; }
[data-testid="stMetricDelta"]:has(svg[aria-label*="up"]) { color: #34D399 !important; }
[data-testid="stMetricDelta"] svg[aria-label*="down"] { color: #F43F5E; }
.stButton button {
    border: 1px solid rgba(138, 144, 194, .36);
    border-radius: 8px;
    color: #E6E9FF;
    background: linear-gradient(135deg, #0E1030, #14123A);
    font-family: 'IBM Plex Mono', monospace;
    letter-spacing: .06em;
    transition: border-color .2s ease, box-shadow .2s ease, background .2s ease;
}
.stButton button:hover {
    border-color: #38BDF8;
    color: #E6E9FF;
    background: linear-gradient(135deg, rgba(61, 123, 255, .20), rgba(139, 92, 246, .20));
    box-shadow: 0 0 16px rgba(61, 123, 255, .28);
}
.stButton button[kind="primary"] {
    color: #E6E9FF;
    border-color: #3D7BFF;
    background: linear-gradient(110deg, #3D7BFF, #8B5CF6);
    box-shadow: 0 0 18px rgba(61, 123, 255, .34);
}
.st-key-nova-nav-console [class*="st-key-active_page_tile_"] button {
    width: 100%;
    min-width: 0;
    height: 58px;
    min-height: 58px;
    padding: 8px 6px;
    border-radius: 8px;
    white-space: pre-line;
    font-size: .64rem;
}
.st-key-nova-nav-console [class*="st-key-active_page_tile_"] button[kind="primary"] {
    color: #E6E9FF;
    border-color: #8B5CF6;
    background: linear-gradient(120deg, #3D7BFF, #8B5CF6);
    box-shadow: 0 0 18px rgba(139, 92, 246, .3);
}
[data-testid="stMainBlockContainer"] {
    padding-top: 1.25rem;
    padding-bottom: 2rem;
}
[data-testid="stVerticalBlock"] {
    gap: 1rem;
}
[data-testid="stHorizontalBlock"] {
    align-items: stretch;
    gap: 1rem;
}
h1 {
    margin-bottom: .35rem;
    line-height: 1.1;
}
h2, h3 {
    margin-top: 1.2rem;
    margin-bottom: .4rem;
}
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input,
[data-testid="stSelectbox"] [data-baseweb="select"] > div {
    color: #E6E9FF;
    background: #0E1030;
    border-color: rgba(61, 123, 255, .38);
}
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
        animation-duration: .01ms !important;
        animation-iteration-count: 1 !important;
        scroll-behavior: auto !important;
        transition-duration: .01ms !important;
    }
}
"""

def configure_plotly_theme() -> None:
    pio.templates["nova"] = {
        "layout": {
            "paper_bgcolor": "#060818",
            "plot_bgcolor": "#0E1030",
            "font": {"color": "#E6E9FF", "family": "IBM Plex Mono, monospace"},
            "colorway": [
                "#3D7BFF",
                "#8B5CF6",
                "#38BDF8",
                "#C026D3",
                "#34D399",
                "#F43F5E",
            ],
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
