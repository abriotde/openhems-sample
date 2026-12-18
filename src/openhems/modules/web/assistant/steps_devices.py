"""
Step of the assistant about devices: the list of devices, and the form to add or edit one.
"""
import copy
import streamlit as st
from . import model
from .widgets import bound, entity_input, clear_widgets

# Proposed values for a new device : label => (maximal power in W, minimal run in minutes)
PRESETS = {
    "Autre": (2000, 0),
    "Chauffe-eau": (2400, 30),
    "Véhicule électrique": (2300, 30),
    "Lave-linge": (2200, 120),
    "Lave-vaisselle": (2000, 150),
    "Pompe de piscine": (800, 60),
    "Climatiseur": (1500, 20),
}
STRATEGY_LABELS = {
    "planner": "Payer le moins cher (planification)",
    "offpeak": "Heures creuses",
}
EDITED = "config_assistant_edited_device" # Session key


def _open(position, device):
    clear_widgets("device")
    st.session_state[EDITED] = (position, device)


def _close():
    clear_widgets("device")
    st.session_state.pop(EDITED, None)


def _apply_preset():
    power, min_on = PRESETS[st.session_state.assistant_device_preset]
    st.session_state.assistant_device_max_power = power
    st.session_state.assistant_device_min_on = min_on


def _save(devices):
    position, device = st.session_state[EDITED]
    if position is None:
        devices.append(device)
    else:
        devices[position] = device
    _close()


def _device_form(draft, config):
    position, device = st.session_state[EDITED]
    is_new = position is None
    st.subheader("Nouvel appareil" if is_new else f"Modifier « {device.name} »")
    if is_new:
        st.selectbox("Type d'appareil", list(PRESETS), key="assistant_device_preset",
            on_change=_apply_preset, help="Préremplit la puissance et la durée minimale.")
    bound(st.text_input, "Nom de l'appareil", device, "name", scope="device")
    entity_input("Interrupteur", device, "switch_id", scope="device", domain="switch",
        help_text="L'entité qui allume et éteint l'appareil.")
    entity_input("Capteur de puissance (W)", device, "power_id", scope="device", domain="sensor",
        help_text="L'entité qui donne la puissance consommée par l'appareil.")
    bound(st.number_input, "Puissance maximale (W)", device, "max_power", scope="device",
        min_value=0, step=100)
    choices = model.strategy_choices(draft, config)
    options = list(choices)
    if device.strategy not in options:
        options.append(device.strategy)
    bound(st.selectbox, "Quand le faire fonctionner", device, "strategy", scope="device",
        options=options,
        format_func=lambda k: STRATEGY_LABELS.get(choices.get(k), k or "Non défini"))
    bound(st.slider, "Priorité", device, "priority", scope="device", min_value=0, max_value=100,
        help="Quand la puissance manque, les appareils de priorité haute passent en premier.")
    if draft.solar.enabled and draft.solar.surplus and choices.get(device.strategy)=="planner":
        bound(st.number_input, "Surplus solaire nécessaire (W)", device, "surplus_power",
            scope="device", min_value=0, step=100,
            help="0 : automatique, calculé avec la puissance de l'appareil et les prix.")
    with st.expander("Contraintes"):
        st.caption("Laissez 0 pour ne pas mettre de contrainte.")
        limits = device.limits
        bound(st.number_input, "Durée minimale de marche (minutes)", limits, "min_on",
            scope="device", min_value=0, step=5)
        bound(st.number_input, "Durée minimale d'arrêt (minutes)", limits, "min_off",
            scope="device", min_value=0, step=5)
        bound(st.number_input, "Puissance minimale (W)", limits, "min_power", scope="device",
            min_value=0, step=10,
            help="En dessous, l'appareil est considéré comme ne travaillant pas : "
                "son temps restant est mis en pause et vous êtes prévenu.")
        if limits.min_power>0:
            bound(st.number_input, "Délai avant de réagir (secondes)", limits, "min_power_delay",
                scope="device", min_value=0, step=10)
    errors = model.check_device(device)
    for error in errors:
        st.caption(f":material/error: {error}")
    with st.container(horizontal=True):
        st.button("Enregistrer l'appareil", key="assistant_device_save", type="primary",
            icon=":material/check:", disabled=bool(errors),
            on_click=_save, args=(draft.devices,))
        st.button("Annuler", key="assistant_device_cancel", on_click=_close)


def _device_list(draft, config):
    choices = model.strategy_choices(draft, config)
    if not draft.devices:
        st.info("Aucun appareil pour le moment.")
    for position, device in enumerate(draft.devices):
        with st.container(border=True, horizontal=True, vertical_alignment="center"):
            mode = STRATEGY_LABELS.get(choices.get(device.strategy), device.strategy)
            details = f"{device.max_power} W · priorité {device.priority}"
            st.markdown(f"**{device.name}**  \n{details}" + (f" · {mode}" if mode else ""))
            st.button("Modifier", key=f"assistant_edit_{position}", icon=":material/edit:",
                on_click=_open, args=(position, copy.deepcopy(device)))
            st.button("Supprimer", key=f"assistant_delete_{position}", icon=":material/delete:",
                on_click=draft.devices.pop, args=(position,))
    new_device = model.Device(
        strategy=next(k for k, v in model.strategy_choices(draft, config).items()
            if v=="planner"))
    st.button("Ajouter un appareil", key="assistant_add_device", icon=":material/add:",
        on_click=_open, args=(None, new_device))


def devices_step(draft, config):
    """Devices to drive. Return the problems preventing to go on."""
    if EDITED in st.session_state:
        _device_form(draft, config)
        return ["Enregistrez ou annulez l'appareil en cours de modification."]
    _device_list(draft, config)
    return []
