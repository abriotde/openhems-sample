"""
Configuration assistant : a step by step form to create or update the OpenHEMS configuration.
"""
import difflib
import jsonschema
import streamlit as st
from openhems.modules.web.config_secrets import mask_config
from . import model
from .config_file import load_config, save_config, dump_config
from .steps_energy import grid_step, solar_step, battery_step
from .steps_devices import devices_step, EDITED
from .widgets import clear_widgets

RUNNING = "running"
CLOSED = "closed"
STATE = "config_assistant" # Session key


class Wizard:
    """
    State of the assistant : the current step and the draft being edited.
    """
    def __init__(self, config_path):
        self.config_path = config_path
        self.config = load_config(config_path)
        self.draft = model.load_draft(self.config)
        self.step = 0
        self.outcome = RUNNING
        self.saved = False

    def steps(self):
        """List of (title, function which displays the step and returns problems)"""
        return [
            ("Bienvenue", self.welcome_step),
            ("Réseau et contrat", lambda: grid_step(self.draft)),
            ("Panneaux solaires", lambda: solar_step(self.draft)),
            ("Batterie", lambda: battery_step(self.draft)),
            ("Appareils", lambda: devices_step(self.draft, self.config)),
            ("Récapitulatif", self.summary_step),
        ]

    def go(self, delta:int):
        """Move to another step."""
        self.step += delta
        clear_widgets()

    def close(self):
        """Leave the assistant."""
        self.outcome = CLOSED
        clear_widgets()
        st.session_state.pop(EDITED, None)

    def save(self):
        """Write the new configuration."""
        new_config = model.build_config(self.draft, self.config)
        try:
            save_config(new_config, self.config_path, backup=True)
        except jsonschema.exceptions.ValidationError as e:
            st.session_state.assistant_save_error = (
                f"{'.'.join(str(p) for p in e.absolute_path)} : {e.message}")
        except OSError as e:
            st.session_state.assistant_save_error = str(e)
        else:
            self.saved = True
            st.session_state.conf_has_updated_running = True

    def welcome_step(self):
        """Explain what the assistant does."""
        st.markdown("En quelques étapes, décrivez votre installation : "
            "compteur, contrat, panneaux solaires, batterie et appareils à piloter.")
        if self.config.get("network", {}).get("nodes"):
            st.info("L'assistant est prérempli avec votre configuration actuelle. "
                "Les paramètres qu'il ne connaît pas sont conservés.")
        st.caption("Rien n'est enregistré avant la dernière étape, "
            "qui vous montrera les changements.")
        return []

    def summary_step(self):
        """Show the warnings and the changes, and allow to save."""
        for warning in model.get_warnings(self.draft, self.config):
            st.warning(warning, icon=":material/warning:")
        before = dump_config(self.config)
        after = dump_config(model.build_config(self.draft, self.config))
        if before==after:
            st.info("Aucune modification par rapport à la configuration actuelle.")
        else:
            st.markdown("Voici ce qui va changer dans votre fichier de configuration :")
            # Displayed: without the secrets (they can be in the context lines).
            shown_before = dump_config(mask_config(self.config))
            shown_after = dump_config(mask_config(model.build_config(self.draft, self.config)))
            diff = difflib.unified_diff(shown_before.splitlines(), shown_after.splitlines(),
                "Configuration actuelle", "Nouvelle configuration", lineterm="")
            st.code("\n".join(diff), language="diff")
            st.caption("L'ancien fichier sera conservé avec l'extension .bak "
                "(les commentaires du fichier YAML ne sont pas repris).")
        error = st.session_state.pop("assistant_save_error", None)
        if error:
            st.error(error, title="La configuration n'a pas pu être enregistrée")
        return [] if before!=after else ["Rien à enregistrer."]

    def render(self):
        """Display the current step, with the navigation buttons."""
        if self.saved:
            st.success("Vérifiez la configuration si besoin, puis redémarrez OpenHEMS "
                "pour qu'elle soit prise en compte.", title="Configuration enregistrée")
            st.button("Voir le fichier YAML", key="assistant_done", on_click=self.close)
            return
        steps = self.steps()
        title, display = steps[self.step]
        st.title("Assistant de configuration")
        st.progress(self.step / (len(steps)-1),
            text=f"Étape {self.step+1} sur {len(steps)}")
        st.header(title)
        errors = display()
        is_last = self.step==len(steps)-1
        editing = EDITED in st.session_state
        if not editing:
            for error in errors:
                st.caption(f":material/info: {error}")
            with st.container(horizontal=True):
                if self.step>0:
                    st.button("Précédent", key="assistant_previous",
                        icon=":material/arrow_back:", on_click=self.go, args=(-1,))
                if is_last:
                    st.button("Enregistrer la configuration", key="assistant_save",
                        type="primary", icon=":material/save:", disabled=bool(errors),
                        on_click=self.save)
                else:
                    st.button("Commencer" if self.step==0 else "Suivant", key="assistant_next",
                        type="primary", icon=":material/arrow_forward:", icon_position="right",
                        disabled=bool(errors), on_click=self.go, args=(1,))
                st.button("Quitter l'assistant", key="assistant_quit", on_click=self.close)


def run_assistant(config_path) -> bool:
    """
    Display the assistant for the configuration file 'config_path'.
    :return: False when the user left the assistant.
    """
    if STATE not in st.session_state:
        clear_widgets()
        st.session_state[STATE] = Wizard(config_path)
    wizard = st.session_state[STATE]
    if wizard.outcome==CLOSED:
        del st.session_state[STATE]
        return False
    wizard.render()
    return True
