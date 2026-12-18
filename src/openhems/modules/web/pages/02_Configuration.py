"""
Page for OpenHEMS configuration, with two modes:
- YAML editor: edit the configuration as a YAML file (with validation)
- Assistant: a step-by-step assistant to fill the configuration
  (see openhems.modules.web.assistant)
"""
from enum import Enum
import yaml
import jsonschema
import streamlit as st
from streamlit_monaco_yaml import monaco_editor
from openhems.modules.util import obj_differ
from openhems.modules.web import OpenhemsHTTPServer
from openhems.modules.web.assistant import run_assistant
from openhems.modules.web.assistant.config_file import (
    load_schema, validate_config, dump_config, write_atomic
)
from openhems.modules.web.config_secrets import (
    MASK, mask_text, unmask, SecretProtectionException
)

class ConfigEditionState(Enum):
    """
    State machine for configuration edition page,
    to switch between YAML editor and assistant
    """
    YAML_EDITOR = 0
    ASSISTANT_WARNING = 1
    ASSISTANT = 2

def yaml_editor_page(config_page, conf):
    """
    Display the YAML editor page (as plaintext). Secrets are masked.
    """
    st.title("✍️ Éditeur YAML Avancé")
    json_schema = load_schema()
    state = ConfigEditionState.YAML_EDITOR.value
    use_running = (not st.session_state.conf_has_updated_running) and st.session_state.conf_differs
    if use_running:
        # We edit the running conf (Can be many files combined). It will replace the main file.
        initial_text = mask_text(dump_config(conf))
    else:
        with open(config_page, "r", encoding="utf-8") as f1:
            initial_text = mask_text(f1.read())
    st.caption(f"Les jetons et mots de passe sont cachés (`{MASK}`). "
        "Laissez tel quel pour les conserver, ou remplacez pour les changer.")
    monaco_return = monaco_editor(
        initial_text,
        schema=json_schema,
        height=500,
        # a unique key avoids to reload the editor each time the content changed
        key="monaco_editor",
    )
    if monaco_return is not None:
        yaml_content = monaco_return.get('text')
    else:
        yaml_content = initial_text # Force generate error
    try:
        validate_config(config=yaml_content, schema=json_schema)
        st.success("✅ Fichier YAML valide !")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("💾 Sauvegarder"):
                paths = st.session_state.configurator.get_paths_list()
                try:
                    to_save = unmask(yaml_content, paths, config_page)
                except SecretProtectionException as e:
                    st.error(str(e))
                else:
                    # Not validated again: an error message would quote the secrets.
                    write_atomic(config_page, to_save)
                    st.session_state.conf_has_updated_running = True # (even if no change)
                    st.success("✅ Fichier YAML sauvegardé !")
        with col2:
            if st.button("✏️ Assistant d'édition de configuration"):
                state = ConfigEditionState.ASSISTANT_WARNING.value
    except (jsonschema.exceptions.ValidationError, jsonschema.exceptions.SchemaError) as e:
        st.error(f"❌ Fichier YAML invalide selon le schéma JSON. : {e}")
    except yaml.YAMLError:
        st.error("❌ Fichier YAML invalide.")
    return state

# @st.cache_data(ttl=3600)
def get_current_configuration():
    """
    return the current configuration, the running one if configurator_path has not been edited,
    configurator_path else. Set 'conf_has_updated_running'.
    """
    configurator_path = st.session_state.configurator_path
    if st.session_state.conf_has_updated_running:
        print("get_current_configuration(",configurator_path,")")
        with open(configurator_path, "r", encoding="utf-8") as f1:
            return yaml.safe_load(f1)
    else:
        conf0 = st.session_state.configurator.retrieve_yaml_config()
        with open(configurator_path, "r", encoding="utf-8") as f1:
            conf1 = yaml.safe_load(f1)
        if obj_differ(conf0, conf1):
            st.session_state.conf_differs = True
        else:
            st.session_state.conf_differs = False
        return conf0
    return {}

def configure_page():
    """
    Main function to display the configuration page.
    It manages the state of the page (YAML editor or assistant).
    """
    # Manage the page
    # pylint: disable=too-many-branches
    if 'configurator_path' not in st.session_state:
        OpenhemsHTTPServer.init_session()
    configurator_path = st.session_state.configurator_path
    conf = get_current_configuration()
    if st.session_state.conf_has_updated_running:
        st.warning("⚠️ La configuration a été modifiée,\n " \
            "pour la prendre en compte veuillez redémarrer"
        )
    has_nodes = len(conf.get("network", {}).get("nodes", [])) != 0
    if "config_ui_editor" in st.session_state:
        edition_state = st.session_state.config_ui_editor
    elif not has_nodes:
        edition_state = ConfigEditionState.ASSISTANT.value
    else:
        edition_state = ConfigEditionState.YAML_EDITOR.value
    new_state = edition_state
    if edition_state==ConfigEditionState.ASSISTANT.value:
        if not run_assistant(configurator_path):
            new_state = ConfigEditionState.YAML_EDITOR.value
    elif edition_state==ConfigEditionState.ASSISTANT_WARNING.value:
        st.warning(
            "**⚠️ Risque de perte d’informations ou de formatage**\n\n"
            "L’assistant réécrit le fichier de configuration : les commentaires"
            " et la mise en page seront perdus (une copie .bak est conservée)."
            " Souhaitez-vous continuer ?"
        )
        col1, col2 = st.columns(2)
        with col1:
            if st.button("✅ Oui, ouvrir l’assistant"):
                new_state = ConfigEditionState.ASSISTANT.value
        with col2:
            if st.button("❌ Non, annuler"):
                new_state = ConfigEditionState.YAML_EDITOR.value
    elif edition_state==ConfigEditionState.YAML_EDITOR.value:
        new_state = yaml_editor_page(configurator_path, conf)
    if new_state!=edition_state:
        st.session_state.config_ui_editor = new_state
        st.rerun()

configure_page()
