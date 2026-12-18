"""
Dashboard web page to see and manage schedule of devices in OpenHEMS.
"""

import dataclasses
import logging
from datetime import datetime, time
import streamlit as st
import pandas as pd

from openhems.modules.util.cast_utility import CastUtililty

# from openhems.modules.network import OpenHEMSSchedule
from openhems.modules.network.homestate_updater import HomeStateUpdater
from openhems.modules.web.web_streamlit import OpenhemsHTTPServer, get_http_configuration
from openhems.modules.web.config_state import is_restart_needed
from openhems.modules.web import remote_help
from openhems.modules.util import (
 	ConfigurationManager
)
from openhems.modules.web.driver_vpn import (
	VpnDriver
)
from openhems.modules.web.components.streamlit_component import (
    get_device_programm_component
)

@dataclasses.dataclass
class OpenHEMSContext:
    """
    OpenHEMS context used in common with web server and core process
    """
    schedule: dict
    logger: logging.Logger
    configurator: ConfigurationManager
    translations: dict
    vpn_driver: VpnDriver
    network: HomeStateUpdater = None

def time2seconds(duration:time):
    """
    Convert datetime.time in seconds.
    """
    ret = duration.hour*3600+duration.minute*60+duration.second
    print("time2seconds(",duration,") = ", ret)
    return ret

def seconds2time(duration:int):
    """
    Convert seconds to datetime.time.
    """
    hour = duration//3600
    t = duration - hour*3600
    minute = t//60
    second = t - minute*60
    print("seconds2time(",duration,") = ", hour, minute, second)
    ret = time(hour, minute, second)
    return ret

def schedules_dict2dataframe(schedule):
    """
    Convert schedule dict to a pandas DataFrame for display in Streamlit
    """
    data = []
    for node_id, node in schedule.items():
        timeout = node.get("timeout_dt", None)
        if timeout is not None:
            timeout = datetime.strptime(timeout, "%Y-%m-%d %H:%M")
        duration = seconds2time(int(node.get("duration", 0))) # node['duration'] can be float.
        row = {
            "ID": node_id,
            "Name": node.get("name", ""),
            "Duration": duration,
            "Timeout": timeout
        }
        data.append(row)
    df = pd.DataFrame(data)
    return df

def update_schedule_from_dataframe(schedules, edited_df):
    """
    Update the schedule dict based on the edited DataFrame from Streamlit
    """
    updated = False
    schedule_keys = list(schedules.keys())
    for i, row in edited_df.iterrows():
        if i < len(schedule_keys):
            # print("Row:", row)
            node_id = schedule_keys[i]
            duration = time2seconds(row.get("Duration"))
            if duration == 0:
                duration = None
            timeout = row.get("Timeout")
            if not pd.notna(timeout):
                # st.info(f"No timeout provided for node_id: {node_id}, {timeout}")
                timeout = None
            elif isinstance(timeout, datetime):
                # print("Convert timeout to string:", timeout)
                timeout = timeout.strftime("%Y-%m-%d %H:%M")
            # else:
            #     st.info(f"Timeout provided for node_id: {node_id}: ·{timeout}·")
            schedule = schedules.get(node_id)
            duration_orig = schedule.get("duration")
            timeout_orig = schedule.get("timeout_dt")
            # print(f"Original schedule for node_id {node_id}:
            #   duration={duration_orig}/{duration},
            #   timeout={timeout_orig}/{timeout}",
            #   file=sys.stderr)
            if duration_orig != duration or timeout_orig != timeout:
                OpenhemsHTTPServer.get_socket_client()\
                    .update_schedule(node_id, duration, timeout)
                updated = True
        # else:
        #     st.info(f"node_id: {i} / {schedule_keys}")
    return updated

def manage_schedules_page(mode=0):
    """
    Generate dashboard page  (to see & manage schedule)
    """
    if mode==0:
        st.title("Gestion des programmations")
    # Get schedules from the UnixSocketServer (core server)
    schedules = OpenhemsHTTPServer.get_socket_client().get_schedule()
    # print("DEBUG schedule:", schedules, file=sys.stderr)
    if schedules is None:
        st.warning("Erreur lors de la récupération des appareils programmables.")
        return

    # Create a DataFrame for display and editing
    # print("manage_schedules_page() : version =", st.version.STREAMLIT_VERSION_STRING,
    #   file=sys.stderr)
    df = schedules_dict2dataframe(schedules)
    # print("DataFrame for schedule:\n", df, file=sys.stderr)

    # Editable
    edited_df = st.data_editor(
        df,
        key="schedules_editor",
        hide_index=True,
        column_config={
            # "ID": st.column_config.TextColumn("ID", disabled=True),
            "Name": st.column_config.TextColumn("Name", disabled=True),
            "Duration": st.column_config.TimeColumn(
                "Duration",
                help="Durée durant laquelle vous souhaitez que l'appareil fonctionne."
            ),
            "Timeout": st.column_config.DatetimeColumn(
                "Timeout",
                help="Date à laquelle l'appareil devrait avoir terminé de fonctionner (optionnel)."
                # format="YYYY-MM-DD HH:mm",
                # default=datetime.now()
            )
        },
        # num_rows="dynamic"  # permet d'ajouter/supprimer des lignes si besoin
    )
    # print("data_editor set : ", edited_df, file=sys.stderr)

    # 0n save
    if st.button("💾 Appliquer les modifications"):
        # st.info(f"Button clicked")
        updated = update_schedule_from_dataframe(schedules, edited_df)
        if updated:
            st.success("Programmations mises à jour !")
        else:
            st.info("Aucune modification détectée.")
        # st.rerun()


# Configuration de la page

def manage_schedules_page2(mode=0):
    """
    New version of the manage_schedules_page function
    using custom Streamlit components for device programming.
    """
    if mode==0:
        st.title("Gestion des programmations")
    if is_restart_needed(get_http_configuration()):
        st.warning("La configuration a été modifiée. Redémarrez OpenHEMS "
            "pour que les modifications soient prises en compte.",
            icon=":material/restart_alt:")
    helper = remote_help.from_session_data(get_http_configuration())
    if helper is not None and helper.expires_at() is not None:
        st.warning("L'aide à distance est activée. Vous pouvez l'arrêter depuis la page Support.",
            icon=":material/lock_open:")
    # Get schedules from the UnixSocketServer (core server)
    schedules = OpenhemsHTTPServer.get_socket_client().get_schedule()
    # print("DEBUG schedule:", schedules, file=sys.stderr)
    if schedules is None:
        st.warning("Erreur lors de la récupération des appareils programmables.")
        return

    error = st.session_state.pop("program_error", None)
    if error:
        st.error(error, title="La programmation n'a pas été enregistrée")

    changed = False
    for node_id, node in schedules.items():
        node["id"] = node_id
        result = get_device_programm_component(node)
        program = result.get("program")
        if program:
            send_program(node_id, dict(program))
            changed = True
    if changed: # Display the new state given by the core
        st.rerun()

def send_program(node_id, program):
    """
    Send to the core the programming asked for a device.
    """
    timeout = program.get("timeout")
    program["timeout"] = None if not timeout or timeout=="0" else \
        CastUtililty.to_type_datetime(timeout).strftime("%Y-%m-%d %H:%M")
    answer = OpenhemsHTTPServer.get_socket_client().program_device(node_id, program)
    if answer is not True:
        st.session_state.program_error = str(answer)

def main():
    """
    Entry point of the web application:
      manage if we display the wall or just the dashboard main tool
    """
    # print("main() called in streamlit_app.py")
    mode = int(st.query_params.get("n", "0"))
    if mode==1: # light mode
        st.markdown(
            """
            <style>
                /* Masquer la barre latérale */
                [data-testid="stSidebar"] {
                    display: none;
                }
                /* Masquer l'en-tête Streamlit */
                header {
                    display: none;
                }
                /* Optionnel : masquer le footer "Made with Streamlit" */
                footer {
                    display: none;
                }
                /* Ajuster la marge pour que le contenu prenne tout l'espace */
                .main > div {
                    padding-top: 0rem;
                }
            </style>
            """,
            unsafe_allow_html=True
        )
        # st.set_page_config(layout="wide")
    else:
        mode = 0
        st.sidebar.title("OpenHEMS")
        st.set_page_config(page_title="OpenHEMS", layout="wide")
        # st.sidebar.page_link("pages/01_Dashboard.py", label="Dashboard")
    # manage_schedules_page(mode)
    manage_schedules_page2(mode)

if __name__ == "__main__":
    main()
