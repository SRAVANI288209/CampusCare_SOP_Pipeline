"""Calm, document-first light theme for the Gradio dashboard.

Colour is reserved for meaning: teal = action, green/amber/red = status.
All colours live in CSS variables so app.py never hard-codes a hex value.
"""
import gradio as gr

PAPER, SURFACE, INK, TEXT = "#eef2f1", "#ffffff", "#16303b", "#2b4249"
MUTED, LINE, ACCENT = "#5b7076", "#d3dddc", "#0f6b73"


def build_theme() -> gr.Theme:
    t = gr.themes.Base(
        primary_hue="teal", neutral_hue="slate",
        font=[gr.themes.GoogleFont("Public Sans"), "ui-sans-serif", "system-ui", "sans-serif"],
        font_mono=[gr.themes.GoogleFont("JetBrains Mono"), "ui-monospace", "monospace"],
    )
    light = dict(
        body_background_fill=PAPER, background_fill_primary=SURFACE, background_fill_secondary=PAPER,
        block_background_fill=SURFACE, block_border_color=LINE, block_border_width="1px",
        block_radius="8px", block_padding="16px", block_title_text_color=INK, block_label_text_color=MUTED,
        body_text_color=TEXT, body_text_color_subdued=MUTED, border_color_primary=LINE,
        input_background_fill=SURFACE, input_border_color=LINE, input_border_color_focus=ACCENT, input_radius="6px",
        button_primary_background_fill=ACCENT, button_primary_background_fill_hover="#0b565d",
        button_primary_text_color="#ffffff", button_secondary_background_fill=SURFACE,
        button_secondary_background_fill_hover=PAPER, button_secondary_text_color=INK,
        button_secondary_border_color=LINE, button_large_radius="6px", button_small_radius="6px",
        checkbox_background_color_selected=ACCENT, table_even_background_fill=SURFACE,
        table_odd_background_fill=PAPER,
    )
    # Same values for dark mode: the app is intentionally light-only.
    return t.set(**light, **{f"{k}_dark": v for k, v in light.items() if v.startswith("#")})


FONT_HEAD_HTML = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@500;600&display=swap">'
)

CUSTOM_CSS = f"""
:root {{
  color-scheme: light;
  --paper:{PAPER}; --surface:{SURFACE}; --ink:{INK}; --text:{TEXT}; --muted:{MUTED};
  --faint:#8a9a9e; --line:{LINE}; --accent:{ACCENT}; --info:#2a6f97;
  --ok:#2f7d4f; --ok-bg:#e3f1e8; --warn:#8a5300; --warn-bg:#fbefd5;
  --err:#b3382c; --err-bg:#f9e3e0; --run:#0f6b73; --run-bg:#dff0f1;
  --serif:'Source Serif 4',Georgia,serif;
}}
body, gradio-app {{ background:var(--paper) !important; color:var(--text) !important; }}
.gradio-container {{ max-width:1560px !important; margin:0 auto !important; padding:16px 20px !important; }}
footer {{ display:none !important; }}
h1,h2,h3 {{ font-family:var(--serif) !important; color:var(--ink) !important; font-weight:600 !important; }}
h2 {{ font-size:24px !important; }} h3 {{ font-size:18px !important; }}
:focus-visible {{ outline:2px solid var(--accent) !important; outline-offset:2px; }}

/* Sidebar: the one dark surface, so navigation reads as the frame */
.sidebar-panel {{ background:var(--ink) !important; border:0 !important; border-radius:10px !important; padding:18px 12px !important; }}
.sidebar-panel .block, .sidebar-panel .form {{ background:transparent !important; border:0 !important; padding:0 !important; }}
.sidebar-panel label span, .sidebar-panel .block-title, .sidebar-panel [data-testid="block-info"] {{ color:#b9cbcf !important; background:transparent !important; }}
.sidebar-panel input, .sidebar-panel .wrap {{ background:#21404c !important; color:#fff !important; border-color:#33566a !important; }}
.brand-box {{ padding:2px 8px 16px; margin-bottom:12px; border-bottom:1px solid #2f4d5a; }}
.brand-title {{ font-family:var(--serif); font-size:20px; font-weight:600; color:#fff; line-height:1.2; }}
.brand-sub {{ font-size:12px; color:#9fb6bb; margin-top:2px; }}
.nav-btn, .nav-btn button {{ justify-content:flex-start !important; text-align:left !important; border:0 !important;
  border-left:3px solid transparent !important; border-radius:0 6px 6px 0 !important; background:transparent !important;
  color:#c6d6d9 !important; font-weight:500 !important; padding:9px 12px !important; box-shadow:none !important; }}
.nav-btn:hover, .nav-btn button:hover {{ background:#21404c !important; color:#fff !important; }}
.nav-btn-active, .nav-btn-active button {{ background:#21404c !important; border-left-color:#7fd1d6 !important; color:#fff !important; font-weight:600 !important; }}
.sidebar-panel button.secondary:not(.nav-btn) {{ background:transparent !important; color:#dbe8ea !important; border:1px solid #3a5b68 !important; }}
.sidebar-note {{ margin-top:16px; padding:10px 12px; border-left:3px solid #e0a63a; background:#21404c;
  color:#e8eff0; font-size:12.5px; line-height:1.5; border-radius:0 6px 6px 0; }}

button.secondary:not(.nav-btn) {{ border:1px solid var(--line) !important; }}
button.stop {{ background:var(--surface) !important; color:var(--err) !important; border:1px solid var(--err) !important; }}
button.stop:hover {{ background:var(--err-bg) !important; }}
.sidebar-note strong {{ color:#fff !important; }}

/* Top bar */
.topbar {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;
  padding:4px 2px 14px; margin-bottom:12px; border-bottom:1px solid var(--line); }}
.topbar-title {{ font-family:var(--serif); font-size:19px; font-weight:600; color:var(--ink); }}
.topbar-sub {{ font-size:12.5px; color:var(--muted); }}
.topbar-badges {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}

/* Cards */
.saas-card, .progress-wrap, .kpi-card {{ background:var(--surface) !important; border:1px solid var(--line) !important; border-radius:8px !important; }}
.saas-card {{ padding:18px !important; }}
.progress-wrap {{ padding:18px; margin-bottom:14px; color:var(--text); }}
.kpi-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:12px; margin-bottom:16px; }}
.kpi-card {{ padding:14px 16px; }}
.kpi-label {{ font-size:13px; color:var(--muted); font-weight:500; margin-bottom:6px; }}
.kpi-value {{ font-family:var(--serif); font-size:32px; font-weight:600; color:var(--ink); line-height:1.1; }}
.kpi-sub {{ font-size:12px; color:var(--faint); margin-top:6px; }}

/* Status badges: a dot + word, never colour alone */
.badge {{ display:inline-flex; align-items:center; gap:6px; padding:2px 9px; border-radius:4px; font-size:12px; font-weight:600; white-space:nowrap; }}
.badge::before {{ content:""; width:7px; height:7px; border-radius:50%; background:currentColor; }}
.kpi-card .badge {{ white-space:normal; }}
.badge-ok {{ background:var(--ok-bg); color:var(--ok); }}
.badge-warn {{ background:var(--warn-bg); color:var(--warn); }}
.badge-err {{ background:var(--err-bg); color:var(--err); }}
.badge-purple {{ background:var(--run-bg); color:var(--run); }}
.badge-muted {{ background:#e6ecec; color:var(--muted); }}

.safety-banner {{ background:var(--warn-bg); border-left:4px solid #d9962b; border-radius:0 6px 6px 0;
  padding:11px 14px; color:#5e3a00; font-size:13px; line-height:1.5; }}

/* Protocol track: three lanes that mirror the real workflow */
.progress-bar-bg {{ height:8px; background:#e1e9e8; border-radius:4px; overflow:hidden; margin-top:12px; }}
.progress-bar-fill {{ height:100%; background:var(--accent); transition:width .35s ease; }}
.track {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; margin-top:16px; }}
@media (max-width:900px) {{ .track {{ grid-template-columns:1fr; }} }}
.lane {{ background:var(--paper); border-radius:8px; padding:12px; }}
.lane-title {{ font-weight:600; color:var(--ink); font-size:14px; margin-bottom:2px; }}
.lane-sub {{ font-size:12px; color:var(--muted); margin-bottom:10px; }}
.dag-node {{ background:var(--surface); border:1px solid var(--line); border-left:4px solid var(--faint);
  border-radius:6px; padding:8px 10px; margin-bottom:8px; display:flex; justify-content:space-between; align-items:center; gap:8px; }}
.dag-node-ok {{ border-left-color:var(--ok); }} .dag-node-run {{ border-left-color:var(--run); }} .dag-node-err {{ border-left-color:var(--err); }}
.dag-name {{ font-size:13.5px; font-weight:600; color:var(--ink); }}
.dag-meta {{ font-size:11.5px; color:var(--faint); }}
.gate {{ border:2px solid #d9962b; background:var(--warn-bg); border-left-width:2px; }}
.gate .dag-name {{ color:#5e3a00; }}
.gate-ok {{ border-color:var(--ok); background:var(--ok-bg); }} .gate-err {{ border-color:var(--err); background:var(--err-bg); }}

/* Tables */
.saas-table-wrap {{ border:1px solid var(--line); border-radius:8px; overflow-x:auto; background:var(--surface); }}
table.saas-table {{ width:100%; border-collapse:collapse; font-size:13.5px; border:0 !important; }}
table.saas-table th, table.saas-table td {{ border-left:0 !important; border-right:0 !important; border-top:0 !important; }}
.nowrap {{ white-space:nowrap; }}
table.saas-table tr {{ border:0 !important; }}
table.saas-table code {{ white-space:nowrap; }}
table.saas-table th {{ background:var(--paper); color:var(--muted); font-weight:600; font-size:12.5px; padding:9px 10px; text-align:left; border-bottom:1px solid var(--line); white-space:nowrap; }}
table.saas-table td {{ padding:9px 10px; border-bottom:1px solid #e6ecec; color:var(--text); vertical-align:top; }}
table.saas-table tr:last-child td {{ border-bottom:0; }}
table.saas-table a {{ color:var(--accent); }}
code {{ font-family:'JetBrains Mono',ui-monospace,monospace; font-size:12px; background:#e6ecec; color:var(--ink); padding:1px 5px; border-radius:3px; }}

/* SOP reader: set like a printed procedure */
.sop-reader {{ background:var(--surface); border:1px solid var(--line); border-radius:8px; padding:28px 36px;
  max-height:680px; overflow-y:auto; line-height:1.7; font-family:var(--serif); font-size:16px; max-width:100%; }}
.sop-reader h1,.sop-reader h2,.sop-reader h3 {{ border-bottom:1px solid var(--line); padding-bottom:6px; }}
.sop-reader table {{ width:100%; border-collapse:collapse; margin:12px 0; font-family:'Public Sans',sans-serif; font-size:13.5px; }}
.sop-reader th,.sop-reader td {{ border:1px solid var(--line); padding:8px 10px; }}
.sop-reader th {{ background:var(--paper); color:var(--ink); }}
.sop-reader blockquote {{ background:var(--warn-bg); border-left:4px solid #d9962b; padding:10px 14px; border-radius:0 6px 6px 0; color:#5e3a00; }}

/* Log console */
.log-console {{ background:var(--surface); border:1px solid var(--line); border-radius:8px; padding:8px 14px;
  font-family:'JetBrains Mono',ui-monospace,monospace; font-size:12px; max-height:320px; overflow-y:auto; }}
.log-line {{ padding:5px 0; border-bottom:1px solid #e6ecec; display:flex; gap:12px; align-items:baseline; }}
.log-line:last-child {{ border-bottom:0; }}
.log-ts {{ color:var(--faint); min-width:142px; }} .log-lvl {{ font-weight:700; min-width:64px; color:var(--run); }}
.log-lvl.WARNING {{ color:var(--warn); }} .log-lvl.ERROR {{ color:var(--err); }}
.log-task {{ color:var(--info); min-width:104px; }} .log-msg {{ color:var(--text); }}

@media (prefers-reduced-motion:reduce) {{ * {{ transition:none !important; }} }}
"""
