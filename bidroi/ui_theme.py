"""Shared visual tokens and responsive layout helpers for BidROI Analyzer."""
from __future__ import annotations

import streamlit as st


def inject_theme() -> None:
    st.markdown(
        """
<style>
:root{--navy:#10233f;--navy-2:#17395f;--teal:#087f78;--teal-soft:#e6f5f2;--ink:#14263d;--muted:#61738a;--line:#dfe7ef;--canvas:#f4f7fb;--amber:#a75c08;--red:#b42332}
html,body,[class*="css"]{font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink)}
.stApp{background:var(--canvas)}
section.main>div{max-width:1480px;padding-top:1.2rem;padding-bottom:3rem}
[data-testid="stSidebar"]{background:var(--navy)}
[data-testid="stSidebar"] *{color:#edf4fb}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] a{display:block;padding:.55rem .7rem;margin:.15rem 0;border-radius:8px;color:#dce9f6;text-decoration:none}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] a:hover{background:#24486e;color:#fff}
h1,h2,h3,h4{font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--navy);letter-spacing:-.025em}
h1{font-size:clamp(1.8rem,4vw,2.7rem)!important;line-height:1.12!important}
h2{font-size:clamp(1.35rem,3vw,1.9rem)!important}
h3{font-size:clamp(1.1rem,2.4vw,1.45rem)!important}
.bidroi-hero{background:var(--navy);border:1px solid #244568;border-radius:18px;padding:clamp(1.15rem,3vw,2.1rem);color:white;margin:.4rem 0 1.2rem}
.bidroi-hero h1{color:white;margin:0 0 .55rem}
.bidroi-hero p{color:#d5e3f1;margin:.2rem 0}
.bidroi-eyebrow{color:#6ed3c4!important;text-transform:uppercase;letter-spacing:.12em;font-size:.75rem;font-weight:700}
.bidroi-credit{font-size:.82rem;color:#b8cde0!important;margin-top:.8rem!important}
.bidroi-demo{display:inline-block;padding:.35rem .65rem;border-radius:999px;background:#fff1d6;color:#754300;font-weight:800;font-size:.75rem;letter-spacing:.08em}
.bidroi-subtle{color:var(--muted);font-size:.92rem}
div[data-testid="stMetric"]{background:#fff;border:1px solid var(--line);border-radius:14px;padding:.9rem 1rem;box-shadow:0 2px 8px rgba(16,35,63,.035);height:100%}
div[data-testid="stMetricValue"]{font-size:clamp(.92rem,1.45vw,1.35rem);line-height:1.2;white-space:normal;overflow-wrap:anywhere;word-break:break-word}
div[data-testid="stMetricLabel"]{font-size:.82rem;line-height:1.25;white-space:normal;color:var(--muted)}
div[data-testid="stMetric"] [data-testid="stMetricDelta"]{white-space:normal}
.stButton>button,[data-testid="stFormSubmitButton"]>button{min-height:2.7rem;border-radius:9px;font-weight:650}
.stButton>button[kind="primary"],[data-testid="stFormSubmitButton"]>button[kind="primary"]{background:var(--teal);border-color:var(--teal)}
.stTextInput input,.stNumberInput input,.stDateInput input,.stTextArea textarea,.stSelectbox [data-baseweb="select"]{border-color:#bdcbd9!important;background:#fff!important;color:#14263d!important}
[data-testid="stExpander"]{border-color:var(--line);border-radius:12px;background:rgba(255,255,255,.75)}
[data-testid="stDataFrame"],[data-testid="stDataEditor"]{border:1px solid var(--line);border-radius:10px;overflow:hidden}
div[data-testid="stCode"] pre{white-space:pre-wrap!important;overflow-wrap:anywhere;word-break:break-word}
hr{border-color:var(--line)}
@media(max-width:640px){
 section.main>div{padding-left:.75rem;padding-right:.75rem;padding-top:.6rem}
 .bidroi-hero{border-radius:14px;margin-top:0}
 div[data-testid="stMetric"]{padding:.7rem .8rem}
 .stButton>button,[data-testid="stFormSubmitButton"]>button{width:100%;min-height:2.9rem}
 [data-testid="stFileUploaderDropzone"]{padding:.7rem}
 [data-testid="stDataFrame"],[data-testid="stDataEditor"]{max-width:100%}
}
</style>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar(project_name: str | None = None, *, demo_mode: bool = False) -> None:
    st.sidebar.markdown("## BidROI Analyzer")
    st.sidebar.caption("Smarter RFP Analysis. Better Project Economics.")
    st.sidebar.markdown("---")
    st.sidebar.markdown("**Navigate**")
    for label, anchor in (
        ("Overview", "dashboard-overview"),
        ("RFP analysis", "rfp-analysis"),
        ("Project economics", "project-economics"),
        ("Financial results", "financial-results"),
        ("Bid Manager assessment", "bid-manager-assessment"),
    ):
        st.sidebar.markdown(f"[{label}](#{anchor})")
    if demo_mode:
        st.sidebar.markdown("<span class='bidroi-demo'>ILLUSTRATIVE DEMO</span>", unsafe_allow_html=True)
    elif project_name:
        st.sidebar.caption(f"Open project · {project_name}")


def render_hero(*, demo_mode: bool = False) -> None:
    badge = "<span class='bidroi-demo'>DEMO · ILLUSTRATIVE DATA</span>" if demo_mode else "<span class='bidroi-eyebrow'>Bid decision workspace</span>"
    st.markdown(
        "<div class='bidroi-hero' id='dashboard-overview'>"
        f"{badge}<h1>BidROI Analyzer</h1>"
        "<p><strong>Smarter RFP Analysis. Better Project Economics.</strong></p>"
        "<p>AI-powered RFP Analysis and Financial Feasibility</p>"
        "<p class='bidroi-credit'>Created by Vivek Bhatt</p></div>",
        unsafe_allow_html=True,
    )
