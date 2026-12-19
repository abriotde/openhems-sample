"""
Data model of the configuration assistant, and its conversion from/to the OpenHEMS configuration.
There is no Streamlit code here.

The main rule : we only write what the user changed. The assistant doesn't know all
possible keys, so anything it doesn't edit is kept as it is in the configuration.
"""
import copy
import dataclasses
import re

# Contract types proposed by the assistant.
BASE = "base"
OFFPEAK = "offpeak"
TEMPO = "tempo"
SOBRY = "sobry"
FRANK = "frank"
FRANCE_LINKY = "france_linky" # Class of the driver of the Linky of France (Conso API)
OTHER = "other" # A contract the assistant can't edit : kept untouched.
CONTRACT_CLASSES = {
    "generic": OFFPEAK, "rteheurescreuses": OFFPEAK, "heurescreuses": OFFPEAK,
    "rtetempo": TEMPO,
    "sobry": SOBRY, "sobrysoflex": SOBRY, "soflex": SOBRY,
    "frank": FRANK, "frankenergie": FRANK, "frankdynamique": FRANK,
}
NEW_CLASSES = {BASE: "generic", OFFPEAK: "generic", TEMPO: "rtetempo",
    SOBRY: "sobry", FRANK: "frank"}
# Contract types which define off-peak hours (needed by the 'offpeak' strategy).
WITH_OFFPEAK_HOURS = (OFFPEAK, TEMPO, SOBRY, FRANK)

REGEXP_HOURS_RANGE = re.compile(
    r"^\s*([01]?\d|2[0-4])\s*[h:]\s*([0-5]\d)?\s*-\s*([01]?\d|2[0-4])\s*[h:]\s*([0-5]\d)?\s*$")


@dataclasses.dataclass
class Contract:
    """Electricity contract"""
    kind: str = BASE
    price: float = 0.25 # Base price, or peak price
    offpeak_price: float = 0.20
    sell_price: float = 0.0
    hours: str = "22h-6h" # Off-peak ranges, comma separated


@dataclasses.dataclass
class Grid:
    """Public power grid"""
    enabled: bool = True
    power_id: str = ""
    max_power: int = 6000
    margin: int = 1000
    can_export: bool = False
    # Linky without instantaneous power (TIC) : the consumption comes from Conso API.
    has_tic: bool = True
    conso_prm: str = ""
    conso_token: str = "" # Typed by the user. Empty : the saved one is kept. Never read back.
    conso_token_saved: bool = False


@dataclasses.dataclass
class Solar:
    """Solar panels, and how to use their surplus"""
    enabled: bool = False
    power_id: str = ""
    max_power: int = 3000
    surplus: bool = True
    surplus_delay: int = 120


@dataclasses.dataclass
class Battery:
    """Home battery"""
    enabled: bool = False
    power_id: str = ""
    level_id: str = ""
    capacity: int = 10000
    max_power_in: int = 2000
    max_power_out: int = 2000


@dataclasses.dataclass
class Limits:
    """Constraints of a device. 0 means no constraint."""
    min_on: int = 0 # minutes
    min_off: int = 0 # minutes
    min_power: int = 0 # W
    min_power_delay: int = 60 # seconds


@dataclasses.dataclass
class Device:
    """A device driven by OpenHEMS"""
    name: str = ""
    switch_id: str = ""
    power_id: str = ""
    max_power: int = 2000
    strategy: str = "planner"
    priority: int = 50
    surplus_power: int = 0 # 0 : automatic
    limits: Limits = dataclasses.field(default_factory=Limits)
    index: int = None # Position in network.nodes of the original configuration. None : new


@dataclasses.dataclass
class Draft:
    """All what the assistant edits"""
    grid: Grid = dataclasses.field(default_factory=Grid)
    contract: Contract = dataclasses.field(default_factory=Contract)
    solar: Solar = dataclasses.field(default_factory=Solar)
    battery: Battery = dataclasses.field(default_factory=Battery)
    devices: list = dataclasses.field(default_factory=list)


# Simple node attributes : attribute of the draft => key in the YAML node
GRID_KEYS = {"power_id": "currentPower", "max_power": "maxPower", "margin": "marginPower"}
SOLAR_KEYS = {"power_id": "currentPower", "max_power": "maxPower"}
BATTERY_KEYS = {"power_id": "currentPower", "level_id": "currentLevel", "capacity": "capacity",
    "max_power_in": "maxPowerIn", "max_power_out": "maxPowerOut"}
DEVICE_KEYS = {"switch_id": "isOn", "power_id": "currentPower", "max_power": "maxPower",
    "strategy": "strategy", "priority": "priority", "surplus_power": "surplusPower"}
# attribute => (key in 'constraints', multiplier from the assistant unit to the YAML one)
LIMIT_KEYS = {"min_on": ("minDurationOn", 60), "min_off": ("minDurationOff", 60),
    "min_power": ("minPower", 1), "min_power_delay": ("minPowerDelay", 1)}


def snake_case(text):
    """
    Convert a string to an identifier: lowercase words separated by "-".
    Accented letters are kept.
    """
    text = re.sub(r"(?<=[a-zà-öø-ÿ0-9])(?=[A-ZÀ-ÖØ-Þ])", " ", text) # Split camelCase
    return "-".join(re.findall(r"[^\W_]+", text.lower()))


def _class_of(node):
    return str(node.get("class", "")).lower()


def _find_node(config, classname):
    """First node of this class, None if there is no one."""
    for node in config.get("network", {}).get("nodes") or []:
        if _class_of(node)==classname:
            return node
    return None


def _read(target, source, keys):
    """
    Fill attributes of 'target' from keys of 'source', when the value has the expected type
    (A maxPower can be a sensor id for example : then we keep the default and don't touch it).
    """
    for attr, key in keys.items():
        value = source.get(key)
        default = getattr(target, attr)
        if isinstance(default, str) and value is not None:
            setattr(target, attr, str(value))
        elif isinstance(default, int) and isinstance(value, (int, float)):
            setattr(target, attr, int(value))


def _get_ci(mapping, *names, default=None):
    """Get a value by key, not case-sensitive (like contracts do)."""
    lower = {str(k).lower(): v for k, v in mapping.items()}
    for name in names:
        if lower.get(name.lower()) not in (None, "", []):
            return lower[name.lower()]
    return default


def _set_ci(mapping, key, value):
    """Set a value by key, replacing the same key written with another case."""
    for existing in list(mapping):
        if str(existing).lower()==key.lower():
            mapping[existing] = value
            return
    mapping[key] = value


def _read_contract(conf) -> Contract:
    contract = Contract()
    classname = str(conf.get("class", "")).lower().removesuffix("contract")
    contract.kind = CONTRACT_CLASSES.get(classname, OTHER)
    hours = _get_ci(conf, "offpeakhoursranges", "hoursRanges", default=[])
    if hours:
        contract.hours = ", ".join(str(h) for h in hours)
    if contract.kind==OFFPEAK:
        generic = classname=="generic"
        contract.price = float(_get_ci(conf, "outRangePrice" if generic else "peakprice",
            default=contract.price))
        contract.offpeak_price = float(_get_ci(conf, "defaultPrice" if generic else "offpeakprice",
            default=contract.offpeak_price))
        if generic and not hours:
            contract.kind = BASE
    contract.sell_price = float(_get_ci(conf, "sellPrice", default=0.0))
    return contract


def _read_device(index, node) -> Device:
    device = Device(name=str(node.get("id", "")), strategy="", index=index)
    _read(device, node, DEVICE_KEYS)
    constraints = node.get("constraints") or {}
    for attr, (key, factor) in LIMIT_KEYS.items():
        value = constraints.get(key)
        if isinstance(value, (int, float)):
            setattr(device.limits, attr, int(value // factor))
    return device


def load_draft(config:dict) -> Draft:
    """
    Create the draft of the assistant from an existing OpenHEMS configuration.
    """
    draft = Draft()
    nodes = config.get("network", {}).get("nodes") or []
    grid = _find_node(config, "publicpowergrid")
    # Without any node, it's a new installation : propose to configure the grid.
    draft.grid.enabled = grid is not None or not nodes
    if grid is not None:
        _read(draft.grid, grid, {"margin": "powerMargin"}) # Old wrong name of marginPower
        _read(draft.grid, grid, GRID_KEYS)
        min_power = grid.get("minPower")
        draft.grid.can_export = isinstance(min_power, (int, float)) and min_power<0
        draft.contract = _read_contract(grid.get("contract") or {})
        driver = _get_driver(config)
        draft.grid.conso_token_saved = bool(driver.get("conso_token"))
        draft.grid.conso_prm = str(driver.get("conso_prm") or "")
        draft.grid.has_tic = not (draft.grid.conso_token_saved and not draft.grid.power_id)
    solar = _find_node(config, "solarpanel")
    if solar is not None:
        draft.solar.enabled = True
        _read(draft.solar, solar, SOLAR_KEYS)
    for strategy in config.get("server", {}).get("strategies") or []:
        if strategy.get("class")=="planner":
            draft.solar.surplus = bool(strategy.get("surplus", False))
            draft.solar.surplus_delay = int(strategy.get("surplusDelay", 120))
            break
    battery = _find_node(config, "battery")
    if battery is not None:
        draft.battery.enabled = True
        _read(draft.battery, battery, BATTERY_KEYS)
    draft.devices = [_read_device(index, node) for index, node in enumerate(nodes)
        if _class_of(node)=="switch"]
    return draft


def _write(node, new, old, keys):
    """Write in 'node' the attributes which changed between 'old' and 'new'."""
    for attr, key in keys.items():
        value = getattr(new, attr)
        if old is None or value!=getattr(old, attr):
            node[key] = value.strip() if isinstance(value, str) else value


def _contract_values(contract:Contract, classname:str) -> dict:
    """attribute => (YAML key, YAML value) for the given contract class."""
    hours = [h.strip() for h in contract.hours.split(",") if h.strip()]
    sell = {"sell_price": ("sellprice", contract.sell_price)}
    if contract.kind==BASE:
        return sell | {"price": ("outRangePrice", contract.price),
            "offpeak_price": ("defaultPrice", contract.price),
            "hours": ("offpeakhoursranges", [])}
    if contract.kind==OFFPEAK:
        generic = classname=="generic"
        return sell | {
            "price": ("outRangePrice" if generic else "peakprice", contract.price),
            "offpeak_price": ("defaultPrice" if generic else "offpeakprice",
                contract.offpeak_price),
            "hours": ("offpeakhoursranges", hours)}
    if contract.kind==TEMPO:
        return {"hours": ("offpeakhoursranges", hours)}
    return {"sell_price": ("sellPrice", contract.sell_price)}


def _build_contract(new:Contract, old:Contract, conf) -> dict:
    if new.kind==OTHER:
        return conf
    same_kind = conf is not None and new.kind==old.kind
    if same_kind:
        classname = str(conf.get("class", "")).lower().removesuffix("contract")
        result = copy.deepcopy(conf)
    else:
        classname = NEW_CLASSES[new.kind]
        result = {"class": classname}
    for attr, (key, value) in _contract_values(new, classname).items():
        if not same_kind or getattr(new, attr)!=getattr(old, attr):
            if same_kind and attr=="hours":
                for alias in [k for k in result if str(k).lower()=="hoursranges"]:
                    del result[alias]
            _set_ci(result, key, value)
            if new.kind==BASE and attr=="price": # Same price all the day
                _set_ci(result, "defaultPrice", value)
    return result


def _build_grid(draft:Draft, old:Draft, node):
    if node is None:
        node = {"id": "reseau", "class": "publicpowergrid"}
        old_grid, old_contract = None, None
    else:
        old_grid, old_contract = old.grid, old.contract
        if "powerMargin" in node: # The core only reads marginPower
            margin = node.pop("powerMargin")
            node.setdefault("marginPower", margin)
    _write(node, draft.grid, old_grid, GRID_KEYS)
    if not draft.grid.has_tic:
        node.pop("currentPower", None) # Without sensor, the core uses Conso API
    if old_grid is None or draft.grid.can_export!=old_grid.can_export:
        node["minPower"] = -draft.grid.max_power if draft.grid.can_export else 0
    node["contract"] = _build_contract(draft.contract, old_contract, node.get("contract"))
    return node


def _build_device(device:Device, old:Device, node, taken_ids):
    if node is None:
        node = {"id": "", "class": "switch"}
    if old is None or device.name!=old.name:
        base = snake_case(device.name) or "appareil"
        new_id, suffix = base, 2
        while new_id in taken_ids:
            new_id, suffix = f"{base}-{suffix}", suffix + 1
        node["id"] = new_id
        taken_ids.add(new_id)
    keys = dict(DEVICE_KEYS)
    if device.surplus_power==0:
        del keys["surplus_power"]
        node.pop("surplusPower", None)
    _write(node, device, old, keys)
    constraints = _build_constraints(device.limits, old.limits if old else None,
        node.get("constraints") or {})
    if constraints:
        node["constraints"] = constraints
    else:
        node.pop("constraints", None)
    return node


def _build_constraints(limits:Limits, old:Limits, constraints:dict) -> dict:
    for attr, (key, factor) in LIMIT_KEYS.items():
        value = getattr(limits, attr)
        if attr=="min_power_delay" or (old is not None and value==getattr(old, attr)):
            continue
        if value==0:
            constraints.pop(key, None)
        else:
            constraints[key] = value * factor
    was_used = old is not None and old.min_power>0
    if limits.min_power==0:
        if old is None or was_used:
            constraints.pop("minPowerDelay", None)
    elif not was_used or limits.min_power_delay!=old.min_power_delay:
        constraints["minPowerDelay"] = limits.min_power_delay
    return constraints


def _build_nodes(draft:Draft, old:Draft, config):
    original = config.get("network", {}).get("nodes") or []
    nodes = copy.deepcopy(original)
    removed = {d.index for d in old.devices} - {d.index for d in draft.devices}
    added = []
    singletons = (
        ("publicpowergrid", draft.grid.enabled),
        ("solarpanel", draft.solar.enabled),
        ("battery", draft.battery.enabled),
    )
    for classname, enabled in singletons:
        node = _find_node({"network": {"nodes": nodes}}, classname)
        if not enabled:
            if node is not None:
                removed.add(nodes.index(node))
            continue
        existing = node is not None
        if classname=="publicpowergrid":
            node = _build_grid(draft, old, node)
        elif classname=="solarpanel":
            node = node if existing else {"id": "panneaux-solaires", "class": classname}
            _write(node, draft.solar, old.solar if existing else None, SOLAR_KEYS)
        else:
            node = node if existing else {"id": "batterie", "class": classname}
            _write(node, draft.battery, old.battery if existing else None, BATTERY_KEYS)
        if not existing:
            added.append(node)
    old_devices = {d.index: d for d in old.devices}
    taken_ids = {str(n.get("id")) for i, n in enumerate(nodes) if i not in removed}
    for device in draft.devices:
        if device.index is None:
            added.append(_build_device(device, None, None, taken_ids))
        else:
            _build_device(device, old_devices[device.index], nodes[device.index], taken_ids)
    return [n for i, n in enumerate(nodes) if i not in removed] + added


def _get_driver(config:dict) -> dict:
    """The 'driver' section, if it is the one of the Linky of France."""
    driver = config.get("driver")
    if isinstance(driver, dict) and str(driver.get("class", "")).lower()==FRANCE_LINKY:
        return driver
    return {}


def _build_driver(draft:Draft, config:dict, result:dict):
    """Write the Linky driver settings, only when the user has no instantaneous power."""
    grid = draft.grid
    if not grid.enabled or grid.has_tic:
        return
    driver = result.setdefault("driver", {})
    if not _get_driver(config):
        driver.clear()
        driver.update({"class": FRANCE_LINKY, "version": 2.0})
    saved = _get_driver(config)
    if grid.conso_prm.strip()!=str(saved.get("conso_prm") or ""):
        driver["conso_prm"] = grid.conso_prm.strip()
    if grid.conso_token.strip():
        driver["conso_token"] = grid.conso_token.strip()


def _build_strategies(draft:Draft, old:Draft, config):
    strategies = copy.deepcopy(config.get("server", {}).get("strategies") or [])
    known = {s.get("id", s.get("class")) for s in strategies}
    for device in draft.devices:
        if device.strategy in ("planner", "offpeak") and device.strategy not in known:
            strategies.append({"class": device.strategy, "id": device.strategy})
            known.add(device.strategy)
    had_planner = any(
        s.get("class")=="planner" for s in config.get("server", {}).get("strategies") or [])
    for strategy in strategies:
        if strategy.get("class")!="planner":
            continue
        if not draft.solar.enabled:
            strategy.pop("surplus", None)
            strategy.pop("surplusDelay", None)
        elif not had_planner or draft.solar!=old.solar:
            strategy["surplus"] = draft.solar.surplus
            if draft.solar.surplus:
                strategy["surplusDelay"] = draft.solar.surplus_delay
    return strategies


def build_config(draft:Draft, config:dict) -> dict:
    """
    Return a new OpenHEMS configuration : 'config' with the changes of the draft.
    'config' is not modified.
    """
    old = load_draft(config)
    result = copy.deepcopy(config)
    result.setdefault("network", {})["nodes"] = _build_nodes(draft, old, config)
    _build_driver(draft, config, result)
    strategies = _build_strategies(draft, old, config)
    if strategies or "strategies" in result.get("server", {}):
        result.setdefault("server", {})["strategies"] = strategies
    return result


def strategy_choices(draft:Draft, config:dict) -> dict:
    """
    Strategies a device can use : id => class.
    """
    choices = {s.get("id", s.get("class")): s.get("class")
        for s in config.get("server", {}).get("strategies") or []}
    classes = set(choices.values())
    if "planner" not in classes:
        choices["planner"] = "planner"
    if "offpeak" not in classes and draft.grid.enabled \
            and draft.contract.kind in WITH_OFFPEAK_HOURS:
        choices["offpeak"] = "offpeak"
    return choices


def check_grid(draft:Draft) -> list:
    """Return the problems which prevent to use this grid configuration."""
    errors = []
    if not draft.grid.enabled:
        return errors
    if draft.grid.has_tic:
        if not draft.grid.power_id.strip():
            errors.append("Indiquez le capteur de puissance du compteur.")
    else:
        if not re.fullmatch(r"\d{14}", draft.grid.conso_prm.strip()):
            errors.append("Le PRM du compteur Linky comporte 14 chiffres.")
        if not draft.grid.conso_token.strip() and not draft.grid.conso_token_saved:
            errors.append("Indiquez le token de Conso API.")
    if draft.grid.margin>=draft.grid.max_power:
        errors.append("La marge de sécurité doit être inférieure à la puissance maximale.")
    if draft.contract.kind in (OFFPEAK, TEMPO):
        ranges = [h for h in draft.contract.hours.split(",") if h.strip()]
        if not ranges:
            errors.append("Indiquez au moins une plage d'heures creuses.")
        for hours in ranges:
            if not REGEXP_HOURS_RANGE.match(hours):
                errors.append(f"Plage horaire invalide : « {hours.strip()} » (exemple : 22h-6h).")
    return errors


def check_solar(draft:Draft) -> list:
    """Return the problems of the solar panels configuration."""
    if draft.solar.enabled and not draft.solar.power_id.strip():
        return ["Indiquez le capteur de production solaire."]
    return []


def check_battery(draft:Draft) -> list:
    """Return the problems of the battery configuration."""
    errors = []
    if draft.battery.enabled:
        if not draft.battery.power_id.strip():
            errors.append("Indiquez le capteur de puissance de la batterie.")
        if not draft.battery.level_id.strip():
            errors.append("Indiquez le capteur de niveau de charge de la batterie.")
    return errors


def check_device(device:Device) -> list:
    """Return the problems of a device configuration."""
    errors = []
    if not device.name.strip():
        errors.append("Donnez un nom à l'appareil.")
    # An existing device may have no switch : it's only watched to avoid over-load.
    if device.index is None:
        if not device.switch_id.strip():
            errors.append("Indiquez l'interrupteur qui pilote l'appareil.")
        if not device.power_id.strip():
            errors.append("Indiquez le capteur de puissance de l'appareil.")
    return errors


def get_warnings(draft:Draft, config:dict) -> list:
    """Return things which are valid but probably not what the user wants."""
    warnings = []
    choices = strategy_choices(draft, config)
    classes = {choices.get(d.strategy) for d in draft.devices}
    if not draft.devices:
        warnings.append("Aucun appareil : OpenHEMS n'aura rien à piloter.")
    if draft.solar.enabled and draft.solar.surplus:
        if not draft.grid.can_export:
            warnings.append("Le surplus solaire est détecté quand le capteur du compteur devient "
                "négatif. Vérifiez que l'injection est activée à l'étape « Réseau et contrat ».")
        if "planner" not in classes:
            warnings.append("Le surplus solaire n'agit que sur les appareils en mode "
                "« Payer le moins cher » : aucun appareil ne l'utilise.")
    if "offpeak" in classes and draft.contract.kind not in WITH_OFFPEAK_HOURS + (OTHER,):
        warnings.append("Des appareils sont en mode « Heures creuses » "
            "mais le contrat n'a pas d'heures creuses.")
    if draft.grid.enabled and not draft.grid.has_tic:
        warnings.append("Sans puissance instantanée, OpenHEMS ne voit pas la consommation réelle "
            "de la maison : il ne peut pas vous protéger d'un dépassement de la puissance "
            "souscrite, ni détecter un surplus solaire. Les plannings se basent sur la "
            "consommation habituelle de Conso API (données de la veille).")
    grid = _find_node(config, "publicpowergrid")
    if grid is not None and "powerMargin" in grid:
        warnings.append("Votre configuration utilise `powerMargin`, qu'OpenHEMS ne lit pas "
            "(la marge par défaut s'applique). La clé sera renommée en `marginPower`.")
    return warnings
