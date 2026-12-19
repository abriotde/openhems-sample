"""
Keep the secrets of the configuration (Home-Assistant token...) out of the web interface:
- mask_text() / mask_config() : what can be displayed in a browser,
- unmask() : what to save, from what the browser sent back.
A secret can be replaced from the web interface, but not read,
and not be sent to an other server.
"""
import copy
import json
import re
from pathlib import Path
import yaml

MASK = "__MASQUE__"
SECRET_KEYS = ("long_lived_token", "password")
# Secrets of the other sections. They are only sent to the service of their driver, an address
# which can't be configured, so changing 'api.url' doesn't put them at risk.
OTHER_SECRETS = {"driver": ("conso_token",)}
# Keys which decide where the secrets are sent, and how the server is authenticated.
DESTINATION_KEYS = ("url", "ssl_certificate")
_SECRET_LINE = re.compile(
    r"""(?m)^([ \t]*['"]?(?:"""+"|".join(SECRET_KEYS+("conso_token",))+r""")['"]?[ \t]*:)"""
    r"""[ \t]*(?!['"]{2}[ \t]*$)\S.*$""")
_JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")


class SecretProtectionException(ValueError):
    """
    The configuration can't be saved. The message is displayed to the user.
    """


def _api(config) -> dict:
    api = config.get("api") if isinstance(config, dict) else None
    return api if isinstance(api, dict) else {}


def _section(config, name) -> dict:
    section = config.get(name) if isinstance(config, dict) else None
    return section if isinstance(section, dict) else {}


def _secret_sections(config):
    """(section, keys of secrets) of every section with secrets."""
    return [(_api(config), SECRET_KEYS)] + [
        (_section(config, name), keys) for name, keys in OTHER_SECRETS.items()]


def _dump(config) -> str:
    return yaml.safe_dump(config, sort_keys=False, allow_unicode=True)


def mask_config(config):
    """
    Copy of the configuration with secrets replaced by MASK.
    """
    masked = copy.deepcopy(config)
    for section, keys in _secret_sections(masked):
        for key in keys:
            if section.get(key) not in (None, ""):
                section[key] = MASK
    return masked


def mask_text(text:str) -> str:
    """
    YAML text of the configuration with secrets replaced by MASK.
    Comments and formatting are kept when possible.
    """
    masked = _JWT.sub(MASK, _SECRET_LINE.sub(rf"\1 {MASK}", text))
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError:
        return masked
    expected = mask_config(config)
    for section, keys in _secret_sections(config): # A copy of a secret in a comment
        for key in keys:
            value = str(section.get(key) or "")
            if len(value) >= 8:
                masked = masked.replace(value, MASK)
    try:
        if yaml.safe_load(masked) == expected:
            return masked
    except yaml.YAMLError:
        pass
    return _dump(expected) # Unusual syntax (flow style, multi-line value...)


def _contains_mask(value) -> bool:
    if isinstance(value, dict):
        return any(_contains_mask(k) or _contains_mask(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_contains_mask(v) for v in value)
    return isinstance(value, str) and MASK in value


def _read(path):
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None


def unmask(text:str, paths, main_path) -> str:
    """
    Return the text to save in the main configuration file.
    :param text: configuration as sent back by the browser, with masked secrets
    :param paths: all configuration files, in loading order (later files override)
    :param main_path: the file which will be written
    """
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise SecretProtectionException("Le YAML est invalide.") from e
    if not isinstance(config, dict):
        raise SecretProtectionException("La configuration doit être un dictionnaire YAML.")
    main_path = Path(main_path).resolve()
    stored = _api(_read(main_path))
    api = _api(config)
    typed = {k for k in SECRET_KEYS if api.get(k) not in (None, "", MASK)}
    for key in SECRET_KEYS:
        if api.get(key) == MASK:
            if key in stored:
                api[key] = stored[key]
            else: # It comes from an other file (secret file): keep it there.
                del api[key]
    for name, keys in OTHER_SECRETS.items():
        section, saved = _section(config, name), _section(_read(main_path), name)
        for key in keys:
            if section.get(key) == MASK:
                if key in saved:
                    section[key] = saved[key]
                else: # From an other file (secret file): keep it there.
                    del section[key]
    if _contains_mask(config):
        raise SecretProtectionException(
            f"« {MASK} » représente un secret caché, il ne peut pas être utilisé ailleurs.")

    before, after, overridden = {}, {}, set()
    seen_main = False
    for path in paths:
        is_main = Path(path).resolve() == main_path
        content = _api(_read(path))
        before |= content
        after |= api if is_main else content
        if seen_main:
            overridden |= content.keys()
        seen_main = seen_main or is_main
    if any(before.get(k) != after.get(k) for k in DESTINATION_KEYS):
        for key in SECRET_KEYS:
            if after.get(key) in (None, ""):
                continue
            if key in overridden:
                raise SecretProtectionException(
                    "L'adresse du serveur ne peut pas être changée ici, car le jeton est défini "
                    "dans le fichier de secrets. Modifiez les deux directement sur le boîtier.")
            if key not in typed:
                raise SecretProtectionException(
                    "Vous changez l'adresse du serveur (api.url ou api.ssl_certificate) : "
                    f"par sécurité, saisissez à nouveau « api.{key} ».")

    # Keep the text of the user (comments...) if only masks had to be replaced.
    restored = text
    saved_secrets = dict(stored) | {
        k: v for name, keys in OTHER_SECRETS.items()
        for k, v in _section(_read(main_path), name).items() if k in keys}
    for key in SECRET_KEYS + tuple(k for keys in OTHER_SECRETS.values() for k in keys):
        if key in saved_secrets:
            value = json.dumps(saved_secrets[key])
            restored = re.sub(rf"""(?m)^([ \t]*{key}[ \t]*:[ \t]*)['"]?{MASK}['"]?""",
                lambda m, value=value: m.group(1)+value, restored)
    try:
        if yaml.safe_load(restored) == config and MASK not in restored:
            return restored
    except yaml.YAMLError:
        pass
    return _dump(config)
