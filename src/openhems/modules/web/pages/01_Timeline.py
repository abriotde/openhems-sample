#pylint: disable=invalid-name
"""
Page to see a timeline of passed/futur actions:
 * Passed: when devices were switched on/off (from the recorded history).
 * Futur: when the planner strategy plans to run devices.
"""

from datetime import datetime
import pandas as pd
import plotly.express as px # pylint: disable=import-error
import streamlit as st # pylint: disable=import-error
from openhems.modules.web.web_streamlit import OpenhemsHTTPServer

LABELS = {"past": "Passé", "plan": "Planifié"}
COLORS = {"Passé": "#2e7d32", "Planifié": "#1e88e5"}

def timelines2dataframe(periods):
    """
    Convert periods sent by the core to a pandas DataFrame.
    """
    df = pd.DataFrame(periods, columns=["device", "start", "end", "kind", "source", "reason"])
    df["start"] = pd.to_datetime(df["start"])
    df["end"] = pd.to_datetime(df["end"])
    df["Type"] = df["kind"].map(LABELS)
    return df

def build_figure(df):
    """
    Gantt chart: one row by device, a bar by period, a vertical line for 'now'.
    """
    fig = px.timeline(
        df, x_start="start", x_end="end", y="device", color="Type",
        color_discrete_map=COLORS, hover_data=["source", "reason"],
        category_orders={"device": sorted(df["device"].unique())}
    )
    fig.update_yaxes(title=None, autorange="reversed")
    fig.update_xaxes(title=None)
    # add_vline() fails with datetime on some plotly versions : draw the line by hand.
    now = datetime.now()
    fig.add_shape(type="line", x0=now, x1=now, y0=0, y1=1, yref="paper",
        line={"color": "red", "dash": "dash"})
    fig.add_annotation(x=now, y=1, yref="paper", text="Maintenant", showarrow=False,
        yshift=10)
    fig.update_layout(height=150 + 60 * df["device"].nunique(), legend_title_text="")
    return fig

def timeline_page():
    """
    Page to see a timeline of passed/futur actions
    """
    st.set_page_config(page_title="Timeline", layout="wide")
    st.title("Historique et planification")
    hours_back = st.select_slider(
        "Historique affiché", options=[6, 12, 24, 48, 72, 168], value=24,
        format_func=lambda h: f"{h} h" if h<48 else f"{h//24} jours")

    periods = OpenhemsHTTPServer.get_socket_client().get_timeline(hours_back)
    if periods is None:
        st.warning("Erreur lors de la récupération de la chronologie.")
        return
    if not periods:
        st.info("Aucune action passée ou planifiée à afficher "
            "(L'historique est-il activé, et une stratégie « planner » configurée ?).")
        return
    if isinstance(periods, dict) and "error" in periods:
        st.error(periods["error"])
        return

    df = timelines2dataframe(periods)
    st.plotly_chart(build_figure(df), width="stretch")
    with st.expander("Détails"):
        table = df.sort_values("start")[["device", "Type", "start", "end", "source", "reason"]]
        st.dataframe(table, hide_index=True, width="stretch")

timeline_page()
