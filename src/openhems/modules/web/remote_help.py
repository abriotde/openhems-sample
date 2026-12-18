"""
Remote help: connect the box to a NetBird network, on user demand and for a limited time,
so someone can help to fix a problem.
Available only if environment variable OPENHEMS_VPN=1.

The end of the session is stored in a file, and enforced by watchdog() in the main OpenHEMS
process: it doesn't depend on the browser, and survives a restart.
"""
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

SESSION_DURATION = 2*3600 # Seconds
COMMAND_TIMEOUT = 60
UP_FLAGS = [
    "--disable-auto-connect",  # Don't come back by itself after a reboot
    "--disable-server-routes", # Don't give access to the home network through the box
    "--block-lan-access",
    "--disable-client-routes", # Don't route the box traffic to the helper's networks
    "--disable-dns",           # Don't change the DNS of the box
]


class RemoteHelpException(Exception):
    """
    The remote help can't do what is asked. The message is displayed to the user.
    """


def is_enabled() -> bool:
    """True if the remote help feature is available."""
    return os.environ.get("OPENHEMS_VPN") == "1"


def _netbird(*args) -> str:
    """Run a netbird command and return its output."""
    binary = shutil.which("netbird")
    if binary is None:
        raise RemoteHelpException("NetBird n'est pas installé sur cette machine.")
    try:
        result = subprocess.run([binary, *args], capture_output=True, text=True,
            timeout=COMMAND_TIMEOUT, check=False)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise RemoteHelpException(f"NetBird ne répond pas ({type(e).__name__}).") from e
    if result.returncode != 0:
        error = (result.stderr or result.stdout).strip()[-500:]
        raise RemoteHelpException(f"Erreur NetBird ('{args[0]}') : {error}")
    return result.stdout


class RemoteHelp:
    """
    A remote help session. State is on disk, so any process can use an instance.
    """

    def __init__(self, config_dir):
        self.state_file = Path(config_dir) / ".remote_help.json"
        self.logger = logging.getLogger(__name__)

    def expires_at(self):
        """
        Timestamp of the end of the session, None if there is no session.
        An unreadable file is an expired session.
        """
        try:
            return float(json.loads(self.state_file.read_text(encoding="utf-8"))["expires_at"])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError):
            return 0

    def status(self) -> dict:
        """Status given by NetBird (daemonStatus, netbirdIp...)."""
        try:
            return json.loads(_netbird("status", "--json"))
        except ValueError as e:
            raise RemoteHelpException("Réponse de NetBird incompréhensible.") from e

    def start(self, setup_key:str=""):
        """
        Connect for SESSION_DURATION.
        :param setup_key: NetBird setup key, needed the first time.
        """
        if not is_enabled():
            raise RemoteHelpException("L'aide à distance n'est pas activée.")
        status = self.status().get("daemonStatus")
        if status in ("Connected", "Connecting") and self.expires_at() is None:
            raise RemoteHelpException("NetBird est déjà connecté en dehors d'OpenHEMS.")
        setup_key = setup_key.strip()
        if status in ("NeedsLogin", "LoginFailed", "SessionExpired") and not setup_key:
            raise RemoteHelpException("Saisissez le code d'assistance.")
        # Before connecting: if we crash now, the watchdog will disconnect.
        self.state_file.write_text(
            json.dumps({"expires_at": time.time()+SESSION_DURATION}), encoding="utf-8")
        try:
            if setup_key:
                # By file: command line arguments are visible by other processes.
                with tempfile.NamedTemporaryFile("w", encoding="utf-8") as key_file:
                    key_file.write(setup_key)
                    key_file.flush()
                    _netbird("up", *UP_FLAGS, "--setup-key-file", key_file.name)
            else:
                _netbird("up", *UP_FLAGS)
        except RemoteHelpException:
            try:
                self.stop()
            except RemoteHelpException:
                pass # The session file stays: the watchdog will retry.
            raise
        self.logger.warning("Remote help enabled for %d min.", SESSION_DURATION//60)

    def stop(self):
        """Disconnect. The session is kept if it fails, to retry later."""
        _netbird("down")
        self.state_file.unlink(missing_ok=True)
        self.logger.warning("Remote help disabled.")

    def check(self):
        """Disconnect if the session is over, or if the feature has been disabled."""
        expires_at = self.expires_at()
        if expires_at is None:
            return
        # A deadline too far away means the clock or the file is wrong.
        now = time.time()
        if not is_enabled() or not now < expires_at <= now+SESSION_DURATION:
            try:
                self.stop()
            except RemoteHelpException as e:
                self.logger.error("Fail to disable remote help, will retry : %s", e)


def start_watchdog(config_dir, period=30) -> threading.Thread:
    """
    Start a thread which ends remote help sessions on time.
    """
    remote_help = RemoteHelp(config_dir)
    def watchdog():
        while True:
            remote_help.check()
            time.sleep(period)
    thread = threading.Thread(target=watchdog, name="remote-help-watchdog", daemon=True)
    thread.start()
    return thread


def from_session_data(session_data:dict):
    """
    RemoteHelp for the web pages, None if the feature is not available.
    :param session_data: data written by OpenhemsHTTPServer.define_default_session()
    """
    # pylint: disable=import-outside-toplevel
    from openhems.modules.util import ConfigurationManager
    if not is_enabled():
        return None
    paths = [Path(p) for p in session_data.get("paths") or []]
    main = ConfigurationManager(pathlist=paths[1:]).get_main_yaml_conf_filepath()
    return RemoteHelp(main.parent) if main is not None else None
