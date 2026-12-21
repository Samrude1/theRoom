"""Dark technical lab CSS and shared Plotly layout tokens."""

from __future__ import annotations

from typing import Any

CUSTOM_CSS = """
:root {
    --ar-bg-canvas: #0b1020;
    --ar-bg-surface: #111827;
    --ar-bg-elevated: #1f2937;
    --ar-border: #2b364d;
    --ar-text-primary: #f3f4f6;
    --ar-text-secondary: #9ca3af;
    --ar-accent: #38bdf8;
    --ar-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.gradio-container {
    background: var(--ar-bg-canvas) !important;
    color: var(--ar-text-primary) !important;
    max-width: 1480px !important;
}

body.ar-light-theme,
body.ar-light-theme .gradio-container {
    --ar-bg-canvas: #f8fafc;
    --ar-bg-surface: #ffffff;
    --ar-bg-elevated: #f1f5f9;
    --ar-border: #cbd5e1;
    --ar-text-primary: #0f172a;
    --ar-text-secondary: #475569;
    --ar-accent: #0284c7;
}

body.ar-light-theme .ar-header {
    background: linear-gradient(135deg, #e0f2fe 0%, #f8fafc 65%, #ede9fe 100%);
}

body.ar-light-theme .ar-turn-body strong {
    color: #0f172a;
}

.ar-header {
    padding: 14px 20px;
    border: 1px solid var(--ar-border);
    border-radius: 10px;
    background: linear-gradient(135deg, #0f172a 0%, #111827 65%, #172036 100%);
    margin-bottom: 12px;
}

.ar-header h1 {
    margin: 0;
    font-size: 1.5rem;
    letter-spacing: -0.02em;
    color: var(--ar-text-primary);
}

.ar-header p {
    margin: 4px 0 0 0;
    color: var(--ar-text-secondary);
    font-size: 0.9rem;
}

.ar-feed {
    display: flex;
    flex-direction: column;
    gap: 10px;
    max-height: 680px;
    overflow-y: auto;
    padding-right: 4px;
}

.ar-turn-card {
    background: var(--ar-bg-surface);
    border: 1px solid var(--ar-border);
    border-left: 4px solid var(--ar-accent);
    border-radius: 8px;
    padding: 12px 14px;
}

.ar-turn-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    padding-bottom: 8px;
    border-bottom: 1px solid rgba(43, 54, 77, 0.65);
    margin-bottom: 10px;
    font-size: 0.8rem;
    color: var(--ar-text-secondary);
}

.ar-role-pill {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 600;
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #0b1020;
}

.ar-agent-name {
    color: var(--ar-text-primary);
    font-weight: 600;
    font-size: 0.9rem;
}

.ar-chip {
    background: var(--ar-bg-elevated);
    border: 1px solid var(--ar-border);
    border-radius: 6px;
    padding: 1px 6px;
    font-family: var(--ar-mono);
    font-size: 0.72rem;
    color: var(--ar-text-primary);
}

.ar-turn-body {
    color: var(--ar-text-primary);
    font-size: 0.9rem;
    line-height: 1.6;
    word-break: break-word;
    overflow-wrap: anywhere;
}

.ar-turn-body > :first-child {
    margin-top: 0;
}

.ar-turn-body > :last-child {
    margin-bottom: 0;
}

.ar-turn-body h1,
.ar-turn-body h2,
.ar-turn-body h3,
.ar-turn-body h4 {
    color: var(--ar-text-primary);
    font-weight: 600;
    line-height: 1.35;
    margin: 12px 0 6px 0;
}

.ar-turn-body h1 {
    font-size: 1.12rem;
    padding-bottom: 4px;
    border-bottom: 1px solid rgba(43, 54, 77, 0.6);
}

.ar-turn-body h2 {
    font-size: 1.04rem;
    padding-bottom: 4px;
    border-bottom: 1px solid rgba(43, 54, 77, 0.6);
}

.ar-turn-body h3 {
    font-size: 0.96rem;
}

.ar-turn-body h4 {
    font-size: 0.92rem;
}

.ar-turn-body p {
    margin: 0 0 8px 0;
}

.ar-turn-body strong {
    color: #ffffff;
    font-weight: 600;
}

.ar-turn-body ul {
    list-style-type: disc;
    margin: 4px 0 10px 0;
    padding-left: 1.35rem;
}

.ar-turn-body ol {
    list-style-type: decimal;
    margin: 4px 0 10px 0;
    padding-left: 1.45rem;
}

.ar-turn-body li {
    margin: 3px 0;
}

.ar-turn-body li > p {
    margin: 0;
}

.ar-turn-body code {
    font-family: var(--ar-mono);
    font-size: 0.82rem;
    background: var(--ar-bg-elevated);
    border: 1px solid var(--ar-border);
    border-radius: 4px;
    padding: 1px 5px;
    color: #e2e8f0;
}

.ar-turn-body pre {
    background: var(--ar-bg-canvas);
    border: 1px solid var(--ar-border);
    border-radius: 6px;
    padding: 10px 12px;
    margin: 8px 0 10px 0;
    overflow-x: auto;
    white-space: pre-wrap;
}

.ar-turn-body pre code {
    background: transparent;
    border: none;
    padding: 0;
    font-size: 0.8rem;
    line-height: 1.5;
}

.ar-turn-body blockquote {
    margin: 8px 0;
    padding: 4px 12px;
    border-left: 3px solid var(--ar-accent);
    background: rgba(56, 189, 248, 0.06);
    color: var(--ar-text-secondary);
}

.ar-turn-body table {
    width: 100%;
    border-collapse: collapse;
    margin: 8px 0 10px 0;
    font-size: 0.84rem;
}

.ar-turn-body th,
.ar-turn-body td {
    border: 1px solid var(--ar-border);
    padding: 6px 10px;
    text-align: left;
}

.ar-turn-body th {
    background: var(--ar-bg-elevated);
    color: var(--ar-text-primary);
    font-weight: 600;
}

.ar-turn-body hr {
    border: none;
    border-top: 1px solid var(--ar-border);
    margin: 12px 0;
}

.ar-turn-body a {
    color: var(--ar-accent);
    text-decoration: underline;
    text-underline-offset: 2px;
}

.ar-reasoning {
    margin-top: 10px;
    border: 1px solid var(--ar-border);
    border-radius: 6px;
    background: var(--ar-bg-elevated);
    padding: 6px 10px;
}

.ar-reasoning summary {
    cursor: pointer;
    color: var(--ar-accent);
    font-size: 0.8rem;
    font-weight: 600;
}

.ar-reasoning pre {
    margin: 8px 0 2px 0;
    font-family: var(--ar-mono);
    font-size: 0.76rem;
    line-height: 1.45;
    color: #d1d5db;
    white-space: pre-wrap;
    word-break: break-word;
}

.ar-kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px;
    margin-bottom: 14px;
}

.ar-kpi-card {
    background: var(--ar-bg-surface);
    border: 1px solid var(--ar-border);
    border-radius: 10px;
    padding: 14px 16px;
}

.ar-kpi-label {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--ar-text-secondary);
}

.ar-kpi-value {
    font-size: 1.45rem;
    font-weight: 700;
    font-family: var(--ar-mono);
    color: var(--ar-text-primary);
    margin: 4px 0;
}

.ar-kpi-sub {
    font-size: 0.78rem;
    color: var(--ar-text-secondary);
}

@keyframes ar-clock-spin {
    from { transform: rotate(0deg); }
    to { transform: rotate(360deg); }
}

@keyframes ar-dot-blink {
    0%, 20% { opacity: 0.2; }
    50% { opacity: 1; }
    100% { opacity: 0.2; }
}

.ar-clock-wrap {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    flex-shrink: 0;
    color: var(--ar-accent);
}

.ar-clock-svg {
    width: 22px;
    height: 22px;
    display: block;
}

.ar-clock-ring {
    transform-origin: 12px 12px;
    transform-box: view-box;
    animation: ar-clock-spin 2.2s linear infinite;
}

.ar-clock-minute {
    transform-origin: 12px 12px;
    transform-box: view-box;
    animation: ar-clock-spin 2.4s linear infinite;
}

.ar-clock-hour {
    transform-origin: 12px 12px;
    transform-box: view-box;
    animation: ar-clock-spin 12s linear infinite;
}

.ar-dots span {
    animation: ar-dot-blink 1.4s infinite both;
}

.ar-dots span:nth-child(2) {
    animation-delay: 0.2s;
}

.ar-dots span:nth-child(3) {
    animation-delay: 0.4s;
}

.ar-status-banner {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid var(--ar-border);
    background: var(--ar-bg-surface);
    color: var(--ar-text-primary);
    font-size: 0.85rem;
    line-height: 1.4;
}

.ar-status-running {
    border-color: rgba(56, 189, 248, 0.55);
    background: linear-gradient(90deg, rgba(56, 189, 248, 0.12) 0%, #111827 100%);
}

.ar-status-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
}

.ar-status-title {
    font-weight: 600;
    color: var(--ar-accent);
    font-size: 0.88rem;
}

.ar-status-sub {
    color: var(--ar-text-secondary);
    font-size: 0.78rem;
    overflow-wrap: anywhere;
}

.ar-status-badge {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    flex-shrink: 0;
    background: var(--ar-bg-elevated);
    color: var(--ar-text-secondary);
    border: 1px solid var(--ar-border);
}

.ar-status-msg {
    color: var(--ar-text-primary);
    font-size: 0.82rem;
    overflow-wrap: anywhere;
}

.ar-status-completed {
    border-color: rgba(34, 197, 94, 0.45);
}

.ar-status-completed .ar-status-badge {
    background: rgba(34, 197, 94, 0.16);
    border-color: rgba(34, 197, 94, 0.45);
    color: #4ade80;
}

.ar-status-stopped,
.ar-status-budget_reached {
    border-color: rgba(245, 158, 11, 0.45);
}

.ar-status-stopped .ar-status-badge,
.ar-status-budget_reached .ar-status-badge {
    background: rgba(245, 158, 11, 0.16);
    border-color: rgba(245, 158, 11, 0.45);
    color: #fbbf24;
}

.ar-status-error {
    border-color: rgba(239, 68, 68, 0.5);
}

.ar-status-error .ar-status-badge {
    background: rgba(239, 68, 68, 0.16);
    border-color: rgba(239, 68, 68, 0.5);
    color: #f87171;
}

.ar-thinking-card {
    border-style: dashed;
    border-color: rgba(56, 189, 248, 0.5);
    background: linear-gradient(90deg, rgba(56, 189, 248, 0.08) 0%, #111827 70%);
}

.ar-thinking-body {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 4px 0 2px 0;
}

.ar-thinking-text {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
}

.ar-thinking-label {
    font-weight: 600;
    font-size: 0.9rem;
    color: var(--ar-text-primary);
}

.ar-thinking-phase {
    font-size: 0.8rem;
    color: var(--ar-text-secondary);
}

@media (prefers-reduced-motion: reduce) {
    .ar-clock-ring,
    .ar-clock-minute,
    .ar-clock-hour,
    .ar-dots span {
        animation: none;
    }
}

.ar-kpi-pill {
    display: inline-block;
    padding: 1px 8px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    border: 1px solid var(--ar-border);
    background: var(--ar-bg-elevated);
    color: var(--ar-text-secondary);
}

.ar-kpi-pill-completed {
    background: rgba(34, 197, 94, 0.16);
    border-color: rgba(34, 197, 94, 0.45);
    color: #4ade80;
}

.ar-kpi-pill-stopped,
.ar-kpi-pill-budget_reached {
    background: rgba(245, 158, 11, 0.16);
    border-color: rgba(245, 158, 11, 0.45);
    color: #fbbf24;
}

.ar-kpi-pill-error {
    background: rgba(239, 68, 68, 0.16);
    border-color: rgba(239, 68, 68, 0.5);
    color: #f87171;
}

.ar-kpi-progress {
    width: 100%;
    height: 4px;
    border-radius: 999px;
    background: var(--ar-bg-elevated);
    overflow: hidden;
    margin: 4px 0 6px 0;
}

.ar-kpi-progress-fill {
    height: 100%;
    border-radius: 999px;
    transition: width 0.25s ease;
}

.ar-compare-card {
    background: var(--ar-bg-surface);
    border: 1px solid var(--ar-border);
    border-radius: 10px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
}

.ar-compare-card-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--ar-border);
}

.ar-compare-card-title {
    font-weight: 600;
    font-size: 0.95rem;
    color: var(--ar-text-primary);
}

.ar-compare-card-meta {
    display: flex;
    gap: 6px;
    align-items: center;
}

.ar-compare-card-body {
    max-height: 460px;
    overflow-y: auto;
    padding-right: 4px;
}

.ar-compare-card-body h1 {
    font-size: 1.04rem;
}

.ar-compare-card-body h2 {
    font-size: 0.96rem;
}

.ar-compare-card-body h3,
.ar-compare-card-body h4 {
    font-size: 0.9rem;
}

.ar-feed-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
}

.ar-feed-count {
    font-size: 0.76rem;
    color: var(--ar-text-secondary);
}

.ar-jump-btn {
    font-size: 0.76rem;
    color: var(--ar-accent);
    text-decoration: none;
    padding: 2px 8px;
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.08);
}

.ar-turn-expand {
    margin-top: 8px;
    border-top: 1px solid var(--ar-border);
    padding-top: 6px;
}

.ar-turn-expand summary {
    cursor: pointer;
    color: var(--ar-accent);
    font-size: 0.8rem;
    font-weight: 600;
}

.ar-error-card {
    background: rgba(239, 68, 68, 0.08);
    border-color: rgba(239, 68, 68, 0.45);
}

.ar-error-title {
    font-size: 0.76rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #f87171;
    margin-bottom: 4px;
}

.ar-sticky-bar {
    position: sticky;
    top: 0;
    z-index: 20;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    margin-bottom: 10px;
    border: 1px solid var(--ar-border);
    border-radius: 8px;
    background: rgba(17, 24, 39, 0.94);
    backdrop-filter: blur(6px);
}

.ar-sticky-name {
    font-weight: 600;
    font-size: 0.86rem;
    color: var(--ar-text-primary);
    margin-right: auto;
}

.ar-sticky-running {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--ar-accent);
}

.ar-budget-wrap {
    display: flex;
    align-items: center;
    gap: 8px;
    font-family: var(--ar-mono);
    font-size: 0.75rem;
    color: var(--ar-text-primary);
}

.ar-budget-track {
    width: 72px;
    height: 6px;
    border-radius: 999px;
    background: var(--ar-bg-elevated);
    overflow: hidden;
}

.ar-budget-fill {
    height: 100%;
    border-radius: 999px;
}
"""

PLOTLY_LAYOUT_BASE: dict[str, Any] = {
    "paper_bgcolor": "#111827",
    "plot_bgcolor": "#0b1020",
    "font": {"color": "#f3f4f6", "family": "Inter, system-ui, sans-serif", "size": 12},
    "margin": {"l": 48, "r": 24, "t": 44, "b": 42},
    "legend": {"bgcolor": "rgba(17,24,39,0.7)", "bordercolor": "#2b364d", "borderwidth": 1},
}
