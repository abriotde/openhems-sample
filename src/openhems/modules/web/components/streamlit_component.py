"""
OpenHEMS specific Streamlit component for device programming.
"""

import pathlib
import base64
import streamlit as st

PATH = pathlib.Path(__file__).parent.parent.resolve()


@st.cache_data
def load_file(path):
    """
    Load a file and return its content.
    """
    p = pathlib.Path(path)
    with p.open("r", encoding='utf-8') as file:
        return file.read()

@st.cache_data
def load_image(image_path):
    """
    Load an image file and return its content as HTML code.
    """
    p = pathlib.Path(image_path)
    # print("load_image(", p.absolute(),")")
    if p.suffix.lower() in [".svg"]:
        with p.open("r", encoding='utf-8') as img_file:
            return img_file.read()
    elif p.suffix.lower() in [".png", ".jpg", ".jpeg"]:
        with p.open("rb") as img_file:
            base64_data = base64.b64encode(img_file.read()).decode("utf-8")
            return f"<img src='data:image/{p.suffix[1:]};base64,{base64_data}' />"
    return None



device_programm_component = st.components.v2.component(
    name="device_programm",
    html="""<div id="data-container">Loading data...</div>""",
    js=load_file(PATH / "js/streamlit_component.js"),
    css=load_file(PATH / "css/openhems.css"),
)

TRANSLATIONS = {
    "mode": "Mode",
    "mode_duration": "Pendant une durée",
    "mode_energy": "Un nombre de kWh",
    "mode_cycle": "Un cycle",
    "mode_cheapest": "Aux heures les moins chères ou en surplus",
    "for": "Pendant",
    "before": "Fin avant",
    "until": "Jusqu'à",
    "optional": "(optionnel)",
    "energy": "Énergie à consommer",
    "estimated": "Durée estimée",
    "stop_after": "Terminé après",
    "under": "à",
    "hint_cycle": "L'appareil n'est pas coupé avant la fin de son cycle. Le cycle est terminé "
        "quand sa consommation reste inférieure ou égale au seuil pendant ce délai.",
    "hint_cheapest": "L'appareil fonctionne à chaque fois que l'électricité est au prix le plus "
        "bas ou qu'il y a du surplus solaire, jusqu'à ce que vous l'arrêtiez.",
    "remaining": "Reste",
    "cycle_running": "Cycle programmé",
    "cheapest_running": "Heures les moins chères",
    "apply": "Programmer",
    "update": "Modifier",
    "error_duration": "Indiquez une durée.",
    "error_energy": "Indiquez un nombre de kWh.",
    "error_idle": "Indiquez le délai et le seuil de fin de cycle.",
}

def get_device_programm_component(node, on_program_change=None):
    """
    Get the device programm component data.
    When the user programs the device, the result has a "program" attribute, once.
    """
    if on_program_change is None:
        def on_program_change():
            pass
    component = device_programm_component(
        # Stable identity, even when data (remaining duration) changes.
        key=f"device_programm_{node.get('id', node.get('name', 'id'))}",
        on_program_change=on_program_change,
        data={
            "node": node,
            "id": node.get("id", node.get("name", "id")),
            "translate": TRANSLATIONS,
            "img": {
                "hourglass": load_image(PATH / "img/hourglass.svg"),
                "alarm": load_image(PATH / "img/alarm.svg")
            }
        }
    )
    return component
