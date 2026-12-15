"""
About page for OpenHEMS web interface:
* Display licence
* Thanks to contributors
* Links to documentation and website
"""

import streamlit as st # pylint: disable=E0401
from openhems.modules.util import ProjectConfiguration

def about_page():
    """
    Display the about page of OpenHEMS web interface.
    """
    st.title("À propos d'OpenHEMS")
    conf = ProjectConfiguration()
    st.markdown(f"""
    **{conf.get_name()}** version {conf.get_version()}
    Licence : {conf.get_licence()}
    [Site web]({conf.get_urls().get('Homepage', '#')}) |
    [Documentation]({conf.get_urls().get('Documentation', '#')})
    [Source code]({conf.get_urls().get('Repository', '#')}) |
    [Bug tracker]({conf.get_urls().get('Issues', '#')})
    Contact : {conf.get_contact()}

    N'hésitez pas à contribuer au projet sur [GitHub]({conf.get_urls().get('Source', '#')})
    """)
    # Merci à tous les contributeurs qui ont participé au développement d'OpenHEMS :

about_page()
