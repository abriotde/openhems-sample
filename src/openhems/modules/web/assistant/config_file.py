"""
Read, validate and write the OpenHEMS configuration file.
Shared by the YAML editor and the assistant.
"""
import shutil
from pathlib import Path
import jsonschema
import yaml

SCHEMA_PATH = Path(__file__).parents[3] / "data/openhems.schema.yaml"


def load_config(path) -> dict:
    """
    Load the configuration from a YAML file.
    """
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_schema() -> dict:
    """
    Load the schema for OpenHEMS configuration validation.
    """
    return load_config(SCHEMA_PATH)


def validate_config(config:dict|str, schema=None):
    """
    Validate the OpenHEMS configuration against the schema.
    """
    if schema is None:
        schema = load_schema()
    if isinstance(config, str):
        config = yaml.safe_load(config)
    jsonschema.validate(config, schema)
    return True


def dump_config(config:dict) -> str:
    """
    Configuration as YAML text, keeping the order of keys.
    """
    return yaml.safe_dump(config, sort_keys=False, allow_unicode=True)


def save_config(config:dict|str, path, schema=None, backup:bool=False):
    """
    Save the configuration to a YAML file after validation.
    :param backup: keep the previous file as "<path>.bak"
    """
    validate_config(config, schema)
    text = config if isinstance(config, str) else dump_config(config)
    if backup and Path(path).is_file():
        shutil.copy2(path, str(path)+".bak")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True
