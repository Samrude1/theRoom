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
    margin-bottom: 8px;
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
    line-height: 1.55;
    white-space: pre-wrap;
    word-break: break-word;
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
"""

PLOTLY_LAYOUT_BASE: dict[str, Any] = {
    "paper_bgcolor": "#111827",
    "plot_bgcolor": "#0b1020",
    "font": {"color": "#f3f4f6", "family": "Inter, system-ui, sans-serif", "size": 12},
    "margin": {"l": 48, "r": 24, "t": 44, "b": 42},
    "legend": {"bgcolor": "rgba(17,24,39,0.7)", "bordercolor": "#2b364d", "borderwidth": 1},
}
