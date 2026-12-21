# Style Guide: Agent Room (Dark Technical Lab)

## 1. Visual Direction
A crisp, high-contrast dark-mode technical lab aesthetic designed for long benchmarking sessions, scannable multi-agent transcripts, and readable Plotly telemetry.

---

## 2. Color Tokens
| Token | Hex | Usage |
| :--- | :--- | :--- |
| `--bg-canvas` | `#0b1020` | App background canvas |
| `--bg-surface` | `#111827` | Cards, panels, tabs, input containers |
| `--bg-elevated` | `#1f2937` | Secondary blocks, reasoning `<details>` body |
| `--border-subtle` | `#2b364d` | Dividers, card borders |
| `--text-primary` | `#f3f4f6` | Main copy, headings, KPI values |
| `--text-secondary` | `#9ca3af` | Metadata, timestamps, axis labels |
| `--accent-primary` | `#38bdf8` | Active tabs, primary actions, Leader badge |
| `--accent-worker` | `#a78bfa` | Worker role badge & bars |
| `--accent-challenger` | `#fb7185` | Challenger (Red Team) badge & pulse line |
| `--accent-human` | `#fbbf24` | Human-in-the-Loop injected messages |
| `--accent-system` | `#64748b` | System status & setup messages |

### Verdict & Severity Palette
| State | Hex | Usage |
| :--- | :--- | :--- |
| `APPROVE` / Severity `1` | `#22c55e` | Approved / low risk |
| Severity `2` | `#84cc16` | Minor concern |
| `REVISE` / Severity `3` | `#f59e0b` | Needs revision / moderate issue |
| Severity `4` | `#f97316` | Major flaw |
| `REJECT` / Severity `5` | `#ef4444` | Critical blocker / rejected |

### Plotly Chart Series
- **Input Tokens**: `#38bdf8` (Sky)
- **Output Tokens**: `#a78bfa` (Violet)
- **Reasoning Tokens**: `#f59e0b` (Amber)
- **Cached Tokens**: `#22c55e` (Emerald)
- **Challenger Severity**: `#fb7185` (Rose)
- **Comparison Runs**: `["#38bdf8", "#a78bfa", "#22c55e", "#f59e0b", "#fb7185"]`

---

## 3. Typography
- **UI Sans**: `Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`
- **Monospace** (model IDs, tokens, costs, JSON, reasoning): `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`

---

## 4. Spacing & Radii
- `--space-xs`: `4px`
- `--space-sm`: `8px`
- `--space-md`: `14px`
- `--space-lg`: `20px`
- `--radius-sm`: `6px`
- `--radius-md`: `10px`
- `--radius-pill`: `999px`

---

## 5. Component Patterns
- **Turn Card**: Surface background, subtle 1px border, colored 3px left accent stripe matching role (`leader`, `worker`, `challenger`, `human`, `system`), header row with role pill + agent name + monospace model ID + iteration + cost/latency chips.
- **Reasoning Chain**: Collapsed `<details>` block inside each turn card (`Show reasoning chain`) with monospace dark elevated background.
- **KPI Card**: Surface card with uppercase muted label, bold large primary value, and concise muted subtext.
- **Accessibility**: All text/background pairs target WCAG AA contrast; all dynamic model text is HTML-escaped.
