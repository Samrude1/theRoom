"""UI presentation modules for Agent Room (styles, HTML/Markdown renderers, Plotly charts)."""

from .charts import (
    build_agent_cost_latency_chart,
    build_challenger_pulse_chart,
    build_comparison_outputs,
    build_tokens_chart,
    empty_figure,
    format_run_choices,
)
from .renderers import (
    render_blackboard_markdown,
    render_kpi_cards,
    render_turn_feed,
)
from .styles import CUSTOM_CSS, PLOTLY_LAYOUT_BASE

__all__ = [
    "CUSTOM_CSS",
    "PLOTLY_LAYOUT_BASE",
    "build_agent_cost_latency_chart",
    "build_challenger_pulse_chart",
    "build_comparison_outputs",
    "build_tokens_chart",
    "empty_figure",
    "format_run_choices",
    "render_blackboard_markdown",
    "render_kpi_cards",
    "render_turn_feed",
]
