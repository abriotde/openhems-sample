"""
Detect if the configuration files have been modified since OpenHEMS started.
"""
import hashlib
from pathlib import Path
import yaml


def config_fingerprint(paths) -> str:
    """
    Fingerprint of the content of configuration files.
    Comments and formatting are ignored (unless the YAML is invalid).
    """
    digest = hashlib.sha256()
    for path in paths:
        try:
            content = Path(path).read_bytes()
        except OSError:
            content = b""
        try:
            content = repr(yaml.safe_load(content)).encode("utf-8")
        except yaml.YAMLError:
            pass
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def is_restart_needed(session_data:dict) -> bool:
    """
    True if configuration files changed since the fingerprint of the session was taken.
    :param session_data: data written by OpenhemsHTTPServer.define_default_session()
    """
    started_with = session_data.get("config_fingerprint")
    return started_with is not None \
        and started_with != config_fingerprint(session_data.get("paths") or [])
