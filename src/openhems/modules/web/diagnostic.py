"""
Build a zip with what is needed to help a user remotely: version, configuration,
devices states and logs. It will be sent to someone else, so:
- the configuration is filtered with an allowlist of keys,
- every text is redacted from secrets before being added.
"""
import io
import json
import platform
import re
import sqlite3
import sys
import time
import tomllib
import zipfile
from contextlib import closing
from datetime import datetime
from importlib import metadata
from pathlib import Path
import yaml
from openhems.modules.persistence import OpenHEMSDBServer
from openhems.modules.util import ConfigurationManager, RECOVERABLE_ERRORS
from openhems.modules.web.config_state import is_restart_needed
from openhems.unix_socket_action import UnixSocketAction

MASK = "***"
MAX_LOG_SIZE = 2*1024*1024 # Bytes kept at the end of each log file
MAX_LOG_FILES = 3
EVENTS_DAYS = 7

# Keys of the configuration whose value can be shared. Any other value is masked.
SAFE_KEYS = frozenset("""
    class id type freq slot ratio margin zone vat color nextcolor priority strategy condition
    reverse offhours offconditions offpeakhoursranges peakprice offpeakprice price sellprice
    sellPrice defaultPrice outRangePrice coefficient supplement supplyFee offpeakHours
    maxOffpeakPrice bleu blanc rouge
    currentPower maxPower minPower marginPower surplusPower idlePower idleDelay
    isOn sensor target minDurationOn minDurationOff maxDurationOn maxDurationOff
    maxPowerIn maxPowerOut efficiencyIn efficiencyOut capacity currentLevel
    lowLevel highLevel targetLevel
    moduleModel inverterModel tilt azimuth modulesPerString stringsPerInverter
    horizonHours startPenalty historyDays surplus surplusDelay improvedSecurity
    max_iteration_number initial_temp cooling_factor min_temp max_no_improve cycleDuration
    refCoefficient days_to_retrieve method_ts_round delta_forecast weather_forecast_method
    set_total_pv_sell lp_solver set_nocharge_from_grid set_nodischarge_to_grid
    set_battery_dynamic battery_dynamic_max battery_dynamic_min
    port inDocker loglevel loopDelay network enabled retentionDays maxSizeMB
    language timeZone
""".split())
# Keys whose value is a secret or locates the user: also removed from logs.
SECRET_KEY = re.compile(
    r"token|password|secret|api_?key|username|url|latitude|longitude|prm", re.IGNORECASE)
SECRET_PATTERNS = [
    re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), # JWT, like Home-Assistant tokens
    re.compile(r"(?i)(?<=bearer )\S+"),
    re.compile(r"""(?i)(?<![a-z])((?:token|password|secret|api_?key)['"]?\s*[:=]\s*['"]?)"""
        r"""[^\s'",}]+"""),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"), # Credentials in an URL
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), # Email
]


def filter_config(value, key=None):
    """
    Copy of the configuration where only values of SAFE_KEYS are kept.
    """
    if isinstance(value, dict):
        return {k: filter_config(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [filter_config(v, key) for v in value]
    return value if key in SAFE_KEYS or value in (None, "") else MASK


def find_secrets(value, secret=False) -> set:
    """
    Values of the configuration which must not appear anywhere.
    """
    found = set()
    if isinstance(value, dict):
        for k, v in value.items():
            found |= find_secrets(v, secret or bool(SECRET_KEY.search(str(k))))
    elif isinstance(value, list):
        for v in value:
            found |= find_secrets(v, secret)
    elif secret and value is not None and len(str(value))>=5:
        found.add(str(value))
    return found


def redact(text:str, secrets) -> str:
    """
    Remove known secrets, and what looks like a secret, from text.
    """
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, MASK)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(
            (lambda m: m.group(1)+MASK) if pattern.groups else MASK, text)
    return text


def get_version() -> str:
    """Version of OpenHEMS."""
    pyproject = Path(__file__).parents[4] / "pyproject.toml"
    if pyproject.is_file():
        with open(pyproject, "rb") as f:
            return tomllib.load(f).get("project", {}).get("version", "unknown")
    try:
        return metadata.version("openhems")
    except metadata.PackageNotFoundError:
        return "unknown"


def read_history(db_path) -> dict:
    """
    Latest power of each node, and recent switching events, from the database (read only).
    """
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        def select(query, *params):
            rows = [dict(row) for row in db.execute(query, params)]
            for row in rows:
                row["timestamp"] = datetime.fromtimestamp(row["timestamp"]).isoformat()
            return rows
        return {
            "last_samples": select("SELECT * FROM sample WHERE id IN "
                "(SELECT MAX(id) FROM sample GROUP BY node)"),
            "events": select("SELECT * FROM event WHERE timestamp>=? ORDER BY id DESC LIMIT 2000",
                int(time.time()) - EVENTS_DAYS*86400),
        }


def log_files(log_path) -> list:
    """
    The current log file and the most recent rotated ones.
    """
    if not log_path:
        return []
    path = Path(log_path)
    files = {f for f in path.parent.glob("openhems.????-??-??.log") if f.is_file()}
    if path.is_file():
        files.add(path)
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)[:MAX_LOG_FILES]


def build_diagnostic(session_data:dict, socket_client) -> bytes:
    """
    Return the diagnostic as the content of a zip file.
    A part which fails is replaced by its error: it's used when something is broken.
    :param session_data: data written by OpenhemsHTTPServer.define_default_session()
    """
    paths = [Path(p) for p in session_data.get("paths") or []]
    default_path = ConfigurationManager.DEFAULT_PATH.resolve()
    secrets = set()
    configs = {}
    for path in paths:
        try:
            content = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            # Not the message of the exception: it quotes the file.
            mark = getattr(e, "problem_mark", None)
            content = {"error": "Invalid YAML" + (f" at line {mark.line+1}" if mark else "")}
        except OSError as e:
            content = {"error": type(e).__name__}
        if path.resolve() != default_path:
            secrets |= find_secrets(content)
            if ".secret." not in path.name:
                configs[path.name] = content

    files = {}
    def add(name, producer):
        try:
            files[name] = redact(producer(), secrets)
        except (*RECOVERABLE_ERRORS, ImportError) as e:
            files[name] = redact(f"Fail to get it : {type(e).__name__} : {e}", secrets)
    def dump(data):
        return json.dumps(data, indent=2, ensure_ascii=False, default=str)
    def programs():
        answer = socket_client.send_request(UnixSocketAction.GET_SCHEDULE)
        return dump(answer if answer is not None else {"error": "The core doesn't answer"})
    def history():
        conf = ConfigurationManager(pathlist=paths[1:])
        return dump(read_history(OpenHEMSDBServer._getDbPath(conf))) # pylint: disable=protected-access

    add("info.json", lambda: dump({
        "date": datetime.now().isoformat(timespec="seconds"),
        "openhems": get_version(), "python": sys.version, "system": platform.platform(),
        "restart_needed": is_restart_needed(session_data),
    }))
    add("config.yaml", lambda: yaml.safe_dump(
        {name: filter_config(conf) if not (isinstance(conf, dict) and list(conf)==["error"])
            else conf for name, conf in configs.items()},
        sort_keys=False, allow_unicode=True))
    add("programs.json", programs)
    add("history.json", history)
    logs = log_files(session_data.get("log_path"))
    if not logs:
        files["logs/README.txt"] = "No log file. Logs are only on stdout (ex: docker logs)."
    for log in logs:
        def tail(log=log):
            with open(log, "rb") as f:
                size = f.seek(0, io.SEEK_END)
                f.seek(max(0, size-MAX_LOG_SIZE))
                if size > MAX_LOG_SIZE:
                    f.readline() # Drop the cut line: a cut secret would not be recognized
                return f.read().decode("utf-8", errors="replace")
        add("logs/"+log.name, tail)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()
