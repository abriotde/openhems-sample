"""
Widgets of the configuration assistant, bound to an attribute of the draft.

Streamlit drops the state of a widget which is not displayed, so the draft is the reference:
a widget is initialized from it, and writes its value back.
"""
import streamlit as st
from openhems.modules.web.web_streamlit import OpenhemsHTTPServer

KEY_PREFIX = "assistant_"


def clear_widgets(prefix:str=""):
    """
    Forget the state of widgets, they will be initialized again from the draft.
    """
    for key in list(st.session_state.keys()):
        if str(key).startswith(KEY_PREFIX+prefix):
            del st.session_state[key]


def bound(widget, label:str, target, attr:str, *, scope:str, **kwargs):
    """
    Display 'widget' (st.text_input, st.toggle...) editing target.attr
    """
    key = f"{KEY_PREFIX}{scope}_{attr}"
    st.session_state.setdefault(key, getattr(target, attr))
    value = widget(label, key=key, **kwargs)
    setattr(target, attr, value)
    return value


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_entities() -> list:
    entities = OpenhemsHTTPServer.get_socket_client().list_components()
    if not isinstance(entities, list):
        # Raising avoids to keep the failure in cache.
        raise ConnectionError(str(entities))
    return sorted(str(e) for e in entities)


def get_entities() -> list:
    """
    Entities known by the home automation software, [] if the core can't give them.
    """
    try:
        return _fetch_entities()
    except (ConnectionError, OSError):
        return []


def entity_input(label:str, target, attr:str, *, scope:str, domain:str, help_text:str):
    """
    Choose an entity of the home automation software.
    Entities of 'domain' (exp: "sensor") are listed first.
    It is always possible to type an id, even if the list is not available.
    """
    key = f"{KEY_PREFIX}{scope}_{attr}"
    current = getattr(target, attr)
    st.session_state.setdefault(key, current or None)
    options = sorted(get_entities(), key=lambda e: not e.startswith(domain+"."))
    selected = st.session_state[key]
    if selected and selected not in options:
        options.insert(0, selected)
    value = st.selectbox(label, options, key=key, help=help_text, accept_new_options=True,
        placeholder="Rechercher ou saisir un identifiant")
    setattr(target, attr, value or "")
    return value
