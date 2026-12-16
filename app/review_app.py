"""Streamlit review + trends UI.   Run:  streamlit run app/review_app.py"""
import os
from urllib.parse import urlparse

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from mission_engine.store import Store

load_dotenv()
st.set_page_config(page_title="Mission Engine", layout="wide")
store = Store(os.getenv("MISSION_DB"))

tab_review, tab_trend = st.tabs(["Review (Decide)", "Trends"])

with tab_review:
    runs = store.list_runs()
    if not runs:
        st.info("No runs yet. Start one with: mission run missions/competitor_intelligence.json")
        st.stop()
    labels = {f"#{r['id']} · {r['mission']} · {r['started_at']} · pending {r['n_pending']}": r["id"] for r in runs}
    run_id = labels[st.selectbox("Run", list(labels))]
    for rec in store.get_records(run_id):
        p = rec["payload"]
        icon = {"pending": "🟡", "accepted": "🟢", "rejected": "🔴"}[rec["status"]]
        with st.expander(f"{icon} {p['display_name']}  ·  verified {p['verified_ratio']:.0%}  ·  flags: {len(p['flags'])}"):
            rows, urls = [], []
            for name, c in p["fields"].items():
                rows.append({"field": name, "value": str(c["value"]) if c["value"] is not None else "",
                             "verified": "✅" if c["verified"] else ("—" if c["value"] is None else "⚠️"),
                             "evidence": c["evidence"], "source": c["source_url"] or "",
                             "conflicts": "; ".join(f"{a['value']} ({urlparse(a['source_url']).netloc})" for a in c["alternatives"])})
                for u in [c["source_url"]] + [a["source_url"] for a in c["alternatives"]]:
                    if u and u not in urls:
                        urls.append(u)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                         column_config={"source": st.column_config.LinkColumn("source", display_text="open ↗")})
            if p["flags"]:
                st.warning(", ".join(p["flags"]))
            if urls:
                st.caption("Check the original pages before deciding:")
                cols = st.columns(min(len(urls), 4))
                for i, u in enumerate(urls):
                    cols[i % len(cols)].link_button(f"Open source ↗ {urlparse(u).netloc}", u, key=f"src{rec['id']}_{i}")
            a, r, _ = st.columns([1, 1, 6])
            if a.button("Accept", key=f"a{rec['id']}"):
                store.set_status(rec["id"], "accepted"); st.rerun()
            if r.button("Reject", key=f"r{rec['id']}"):
                store.set_status(rec["id"], "rejected"); st.rerun()

with tab_trend:
    missions = sorted({r["mission"] for r in store.list_runs()})
    mission = st.selectbox("Mission", missions)
    cfg = __import__("json").loads(next(r for r in store.list_runs() if r["mission"] == mission)["config_json"])
    numeric = [f["name"] for f in cfg["result_schema"] if f["type"] in ("number", "integer")]
    if not numeric:
        st.info("This mission has no numeric fields to chart.")
    else:
        field = st.selectbox("Field", numeric)
        pts = store.trend(mission, field)
        if pts:
            df = pd.DataFrame(pts)
            st.line_chart(df.pivot_table(index="started_at", columns="name", values="value", aggfunc="last"))
            st.dataframe(df, hide_index=True, width="stretch")
        else:
            st.info("No accepted records yet. Accept records in the Review tab (needs 2+ runs for a trend).")
