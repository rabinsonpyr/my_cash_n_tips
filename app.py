import hmac
import io
import json
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import requests
import streamlit as st

from excel_parser import parse_workbook

st.set_page_config(page_title="My tips and cash", page_icon="💰")
TZ = ZoneInfo("Europe/Copenhagen")


def today():
    return datetime.now(TZ).date()


# ---------- data ----------
def direct_url(link):
    parts = urlparse(link)
    query = dict(parse_qsl(parts.query))
    query["dl"] = "1"  # dl=1 makes Dropbox send the file itself instead of a web page
    return urlunparse(parts._replace(query=urlencode(query)))


def access_token(cfg):
    token = requests.post(
        "https://api.dropboxapi.com/oauth2/token",
        data={"grant_type": "refresh_token", "refresh_token": cfg["refresh_token"]},
        auth=(cfg["app_key"], cfg["app_secret"]),
        timeout=30,
    )
    if not token.ok:
        raise RuntimeError(f"Dropbox login failed ({token.status_code}): {token.text[:300]}")
    return token.json()["access_token"]


def download_file():
    cfg = st.secrets["dropbox"]
    link = cfg.get("share_link")

    if link and not cfg.get("refresh_token"):
        # Anyone-with-the-link share: no Dropbox login needed.
        res = requests.get(direct_url(link), timeout=60)
        if not res.ok or not res.content.startswith(b"PK"):
            raise RuntimeError(
                "The share link did not give the Excel file. It may need a Dropbox login, "
                "so use the app key, secret and refresh token as well."
            )
        return res.content

    if link:
        url, arg = "https://content.dropboxapi.com/2/sharing/get_shared_link_file", {"url": link}
    else:
        url, arg = "https://content.dropboxapi.com/2/files/download", {"path": cfg["file_path"]}
    res = requests.post(
        url,
        headers={"Authorization": f"Bearer {access_token(cfg)}", "Dropbox-API-Arg": json.dumps(arg)},
        timeout=60,
    )
    if not res.ok:
        raise RuntimeError(f"Dropbox could not give the file ({res.status_code}): {res.text[:300]}")
    return res.content


@st.cache_data(ttl=600, show_spinner="Reading the Excel file from Dropbox...")
def load_data(my_name):
    local = st.secrets.get("LOCAL_EXCEL")  # optional: test with a file on your computer
    content = open(local, "rb").read() if local else download_file()
    sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, header=None)
    df = parse_workbook(sheets, my_name, today().year)
    return df, datetime.now(TZ).strftime("%d %b %H:%M")


def bar_chart(d, col, label, color, total):
    x = alt.X("work_date:O", timeUnit="yearmonthdate", title=None,
              axis=alt.Axis(format="%d %b", labelAngle=-45))
    chart = alt.Chart(d).mark_bar(color=color).encode(
        x=x,
        y=alt.Y(f"{col}:Q", title=f"{label} (DKK)"),
        tooltip=[alt.Tooltip("work_date:T", title="Date", format="%a %d %b %Y"),
                 alt.Tooltip(f"{col}:Q", title=f"{label} (DKK)", format=".2f")],
    )
    if len(d) <= 31:
        chart = chart + alt.Chart(d).mark_text(dy=-6, fontSize=11).encode(
            x=x, y=f"{col}:Q", text=alt.Text(f"{col}:Q", format=".2~f"))
    return chart.properties(height=340, width="container", title=f"{label}: {total:,.2f} DKK")


# ---------- login ----------
if not st.session_state.get("ok"):
    st.title("My tips and cash")
    with st.form("login"):
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Log in"):
            if hmac.compare_digest(password.encode(), st.secrets["APP_PASSWORD"].encode()):
                st.session_state["ok"] = True
                st.rerun()
            st.error("Wrong password.")
    st.stop()

my_name = st.secrets.get("MY_NAME", "Rabinson")
st.title("My tips and cash")
if st.sidebar.button("Log out"):
    st.session_state.clear()
    st.rerun()
if st.sidebar.button("Refresh data now"):
    st.cache_data.clear()
    st.rerun()

try:
    df, fetched = load_data(my_name)
except Exception as e:
    st.error(f"Could not read the Excel file. {e}")
    st.stop()
st.sidebar.caption(f"Data read from Dropbox at {fetched}")

# ---------- layout ----------
first, last = df["work_date"].min(), df["work_date"].max()
tab_range, tab_day = st.tabs(["Date range", "One day"])

# ---------- date range ----------
with tab_range:
    default_start = max(first, last.replace(day=1))
    mode = st.radio("Choose the range with", ["Slider", "Exact dates"], horizontal=True)
    if mode == "Slider" and first < last:
        start, end = st.slider("Date range", min_value=first, max_value=last,
                               value=(default_start, last), format="DD MMM YYYY")
    else:
        c1, c2 = st.columns(2)
        start = c1.date_input("From", value=default_start, min_value=first, max_value=last, key="start")
        end = c2.date_input("To", value=last, min_value=first, max_value=last, key="end")

    if start > end:
        st.error("The first date must not be after the second date.")
    else:
        rng = df[(df["work_date"] >= start) & (df["work_date"] <= end)].copy()
        rng["work_date"] = pd.to_datetime(rng["work_date"])
        cash_days = rng[rng["holder"] & rng["cih"].notna()]

        m1, m2 = st.columns(2)
        m1.metric("Tips total", f"{rng['tips'].sum():,.2f} DKK")
        m2.metric("Cash in hand", f"{cash_days['cih'].sum():,.2f} DKK")

        sub_tips, sub_cash = st.tabs(["Tips", "Cash in hand"])
        with sub_tips:
            if rng.empty:
                st.info("No days in this range.")
            else:
                st.altair_chart(bar_chart(rng, "tips", "Tips", "#1f77b4", rng["tips"].sum()))
        with sub_cash:
            if cash_days.empty:
                st.info("You did not hold the cash on any day in this range.")
            else:
                st.altair_chart(bar_chart(cash_days, "cih", "Cash in hand", "#2ecc71", cash_days["cih"].sum()))

        with st.expander("Show the rows"):
            table = rng.assign(work_date=rng["work_date"].dt.date)[["work_date", "tips", "cih", "holder"]]
            table = table.rename(columns={"tips": "Tips (DKK)", "cih": "Cash in hand (DKK)", "holder": "I held the cash"})
            st.dataframe(table, hide_index=True)
            st.download_button("Download as CSV", table.to_csv(index=False), "my_tips_and_cash.csv", "text/csv")

# ---------- one day ----------
with tab_day:
    pick = st.date_input("Date", value=min(max(today(), first), last),
                         min_value=first, max_value=last, key="pick")
    day_rows = df[df["work_date"] == pick]
    if day_rows.empty:
        st.info(f"There is no entry in the file for {pick:%A} {pick}.")
    else:
        held = day_rows[day_rows["holder"] & day_rows["cih"].notna()]
        st.subheader(f"{pick:%A} {pick}")
        d1, d2 = st.columns(2)
        d1.metric("Tips", f"{day_rows['tips'].sum():,.2f} DKK")
        d2.metric("Cash in hand", f"{held['cih'].sum():,.2f} DKK" if len(held) else "-")
        if held.empty:
            st.caption("You did not hold the cash that day.")
