"""
Support page for OpenHEMS web interface, to get help on a problem:
- download a diagnostic
- allow a remote help with NetBird (if environment variable OPENHEMS_VPN=1)
"""

from datetime import date, datetime
import streamlit as st
from openhems.modules.web.web_streamlit import OpenhemsHTTPServer, get_http_configuration
from openhems.modules.web.diagnostic import build_diagnostic
from openhems.modules.web.remote_help import from_session_data, RemoteHelpException

def diagnostic_section():
    """
    Display the button to download the diagnostic.
    """
    st.subheader("Diagnostic")
    st.write("En cas de problème, téléchargez ce fichier et envoyez-le à la personne qui vous aide.")
    st.caption("Il contient la version, la configuration, les programmations, "
        "l'historique récent des appareils et les journaux. "
        "Les jetons et mots de passe connus sont masqués.")
    # Read here: the callback runs on an other thread, without access to the session.
    session_data = get_http_configuration()
    client = OpenhemsHTTPServer.get_socket_client()
    st.download_button("Télécharger le diagnostic",
        data=lambda: build_diagnostic(session_data, client),
        file_name=f"openhems-diagnostic-{date.today().isoformat()}.zip",
        mime="application/zip", icon=":material/download:", on_click="ignore")

def remote_help_section(remote_help):
    """
    Display the buttons to start/stop a remote help session.
    """
    st.subheader("Aide à distance")
    error = st.session_state.pop("remote_help_error", None)
    if error:
        st.error(error)
    try:
        status = remote_help.status()
    except RemoteHelpException as e:
        status = {}
        st.error(str(e))
    daemon_status = status.get("daemonStatus")
    expires_at = remote_help.expires_at()

    def run(action, *args):
        try:
            action(*args)
        except RemoteHelpException as e:
            st.session_state.remote_help_error = str(e)
        st.rerun()

    if expires_at is not None:
        end = f" jusqu'à {datetime.fromtimestamp(expires_at):%H:%M}" if expires_at else ""
        st.warning(f"L'aide à distance est activée{end}. "
            "La personne qui vous aide peut se connecter à ce boîtier.",
            icon=":material/lock_open:")
        if status.get("netbirdIp"):
            st.write("Adresse à lui communiquer :")
            st.code(status["netbirdIp"].split("/")[0], language=None)
        if st.button("Arrêter l'aide à distance", type="primary"):
            run(remote_help.stop)
    elif daemon_status in ("Connected", "Connecting"):
        st.info("NetBird est déjà connecté en dehors d'OpenHEMS. Rien n'est modifié ici.")
    elif daemon_status:
        st.write("Autorisez une personne de confiance à se connecter à ce boîtier "
            "pour résoudre un problème. L'accès se coupe automatiquement après 2 heures.")
        # Always displayed: NetBird says "Idle" both when registered and after a failed try.
        key = st.text_input("Code d'assistance", type="password",
            help="Le code donné par la personne qui vous aide. Il n'est demandé que "
                "la première fois : laissez vide si vous l'avez déjà saisi.")
        if st.button("Autoriser l'aide à distance", icon=":material/support_agent:"):
            run(remote_help.start, key)

st.title("Support")
diagnostic_section()
helper = from_session_data(get_http_configuration())
if helper is not None:
    remote_help_section(helper)
