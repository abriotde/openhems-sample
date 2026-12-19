"""
Steps of the assistant about energy sources: grid and contract, solar panels, battery.
Each step displays its form and returns the list of problems preventing to go on.
"""
import streamlit as st
from . import model
from openhems.modules.planner.driver.france_linky_api import URL_CREATE_TOKEN, URL_ENEDIS_CONSENT
from .widgets import bound, entity_input

CONTRACT_LABELS = {
    model.BASE: "Prix unique (option Base)",
    model.OFFPEAK: "Heures pleines / heures creuses",
    model.TEMPO: "EDF Tempo",
    model.SOBRY: "Sobry (prix dynamique)",
    model.FRANK: "Frank Énergie (prix dynamique)",
}


def _price(label, contract, attr):
    bound(st.number_input, label, contract, attr, scope="contract",
        min_value=0.0, step=0.01, format="%.4f")


def _contract_form(draft):
    contract = draft.contract
    options = list(CONTRACT_LABELS)
    if contract.kind==model.OTHER:
        options.append(model.OTHER)
    bound(st.selectbox, "Type de contrat", contract, "kind", scope="contract", options=options,
        format_func=lambda k: CONTRACT_LABELS.get(k, "Contrat actuel (conservé tel quel)"))
    kind = contract.kind
    if kind==model.OTHER:
        st.info("Ce contrat ne peut pas être modifié avec l'assistant, il sera conservé.")
    if kind==model.BASE:
        _price("Prix du kWh (€)", contract, "price")
    if kind in (model.OFFPEAK, model.TEMPO):
        bound(st.text_input, "Plages d'heures creuses", contract, "hours", scope="contract",
            help="Séparées par des virgules. Exemple : 22h-6h, 12h30-14h")
    if kind==model.OFFPEAK:
        with st.container(horizontal=True):
            _price("Prix en heures pleines (€/kWh)", contract, "price")
            _price("Prix en heures creuses (€/kWh)", contract, "offpeak_price")
    if kind==model.TEMPO:
        st.caption("Les prix de chaque couleur et la couleur du jour sont gérés par OpenHEMS.")
    if draft.grid.can_export and kind in (model.BASE, model.OFFPEAK, model.SOBRY, model.FRANK):
        _price("Prix de revente du kWh injecté (€)", contract, "sell_price")


def _conso_api_form(grid):
    """Settings of Conso API, for a Linky without instantaneous power."""
    st.info("**Conso API** est un service gratuit qui donne la consommation de votre compteur "
        "Linky, mais seulement celle des jours précédents (disponible le lendemain vers 8h). "
        "OpenHEMS s'en sert pour prévoir votre consommation habituelle.")
    st.markdown(
        f"1. [Créez votre token sur Conso API]({URL_CREATE_TOKEN}) : connectez-vous à votre "
        "espace Enedis et autorisez le partage de vos données.\n"
        f"2. Sur [votre compte Enedis]({URL_ENEDIS_CONSENT}), activez « Enregistrement de la "
        "consommation horaire » et « Collecte de ma consommation horaire ».\n"
        "3. Copiez ici le PRM (14 chiffres) et le token.")
    bound(st.text_input, "PRM du compteur Linky (14 chiffres)", grid, "conso_prm",
        scope="grid", max_chars=14,
        help="Point de livraison, sur votre facture ou dans votre espace Enedis.")
    bound(st.text_input, "Token de Conso API", grid, "conso_token", scope="grid",
        type="password", autocomplete="off",
        placeholder="Token enregistré : laissez vide pour le conserver"
            if grid.conso_token_saved else "Collez le token ici",
        help="Il n'est jamais affiché une fois enregistré.")


def grid_step(draft):
    """Public power grid and electricity contract."""
    grid = draft.grid
    bound(st.toggle, "Je suis raccordé au réseau public", grid, "enabled", scope="grid")
    if grid.enabled:
        st.subheader("Compteur")
        bound(st.toggle, "Mon compteur Linky me donne la puissance instantanée (TIC)", grid,
            "has_tic", scope="grid",
            help="Par exemple avec un module TIC (Zlinky, Ecowatt...) ou un compteur d'énergie "
                "dans Home-Assistant. Sinon, OpenHEMS utilise Conso API.")
        if grid.has_tic:
            entity_input("Capteur de puissance du compteur (W)", grid, "power_id", scope="grid",
                domain="sensor",
                help_text="Puissance soutirée au réseau. Elle doit devenir négative en cas "
                    "d'injection pour que le surplus solaire soit détecté.")
        else:
            _conso_api_form(grid)
        with st.container(horizontal=True):
            bound(st.number_input, "Puissance maximale (W)", grid, "max_power", scope="grid",
                min_value=500, step=500,
                help="La puissance souscrite. Par exemple 6000 pour un abonnement 6 kVA.")
            bound(st.number_input, "Marge de sécurité (W)", grid, "margin", scope="grid",
                min_value=0, step=100,
                help="Puissance qu'OpenHEMS garde libre, pour ne pas faire disjoncter.")
        bound(st.toggle, "Je peux injecter de l'électricité sur le réseau", grid, "can_export",
            scope="grid")
        st.subheader("Contrat d'électricité")
        _contract_form(draft)
    return model.check_grid(draft)


def solar_step(draft):
    """Solar panels and surplus."""
    solar = draft.solar
    bound(st.toggle, "J'ai des panneaux solaires", solar, "enabled", scope="solar")
    if solar.enabled:
        entity_input("Capteur de production solaire (W)", solar, "power_id", scope="solar",
            domain="sensor", help_text="Puissance produite en ce moment par les panneaux.")
        bound(st.number_input, "Puissance maximale des panneaux (W)", solar, "max_power",
            scope="solar", min_value=100, step=100)
        st.subheader("Surplus solaire")
        bound(st.toggle, "Démarrer les appareils programmés quand il y a du surplus", solar,
            "surplus", scope="solar",
            help="Un appareil peut démarrer en dehors des heures prévues si la production "
                "solaire non consommée le rend aussi intéressant que les heures les moins chères.")
        if solar.surplus:
            bound(st.number_input, "Temps de confirmation (secondes)", solar, "surplus_delay",
                scope="solar", min_value=0, step=30,
                help="Le surplus doit durer ce temps pour démarrer un appareil, et manquer ce "
                    "temps pour l'arrêter. Évite de réagir au passage d'un nuage.")
    return model.check_solar(draft)


def battery_step(draft):
    """Home battery."""
    battery = draft.battery
    bound(st.toggle, "J'ai une batterie domestique", battery, "enabled", scope="battery")
    if battery.enabled:
        entity_input("Capteur de puissance de la batterie (W)", battery, "power_id",
            scope="battery", domain="sensor", help_text="Puissance de charge ou de décharge.")
        entity_input("Capteur de niveau de charge (%)", battery, "level_id",
            scope="battery", domain="sensor", help_text="État de charge de la batterie.")
        bound(st.number_input, "Capacité (Wh)", battery, "capacity", scope="battery",
            min_value=100, step=500)
        with st.container(horizontal=True):
            bound(st.number_input, "Puissance de charge maximale (W)", battery, "max_power_in",
                scope="battery", min_value=100, step=100)
            bound(st.number_input, "Puissance de décharge maximale (W)", battery,
                "max_power_out", scope="battery", min_value=100, step=100)
    return model.check_battery(draft)
