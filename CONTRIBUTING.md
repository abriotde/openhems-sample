# Contributing to OpenHEMS

Thank you for your interest! Every kind of help is welcome, and **you don't need to write code** to contribute.

By taking part in this project you agree to follow our [Code of Conduct](CODE_OF_CONDUCT.md).

## Ways to help

* **Use it and tell us.** What works, what doesn't, what is confusing. Use the [discussions](https://github.com/abriotde/openhems-sample/discussions) for questions and ideas, and [issues](https://github.com/abriotde/openhems-sample/issues) for bugs.
* **Beta-test** the Domoticz and Jeedom drivers (`server.network: domoticz` / `jeedom`). They are tested against simulated servers only, so real-world feedback is precious.
* **Add your tariff.** Electricity contracts live in `src/openhems/modules/contract/`. A new one usually means one small class, see `frank_contract.py` or `sobry_contract.py` (both based on `FlexibleContract`).
* **Add or improve a strategy.** Strategies live in `src/openhems/modules/energy_strategy/`.
* **Improve the documentation or the translations** (`docs/source/`, the web interface supports English and French).
* **Review** open pull requests and issues.

## Reporting a bug

Please [open an issue](https://github.com/abriotde/openhems-sample/issues/new/choose) and fill in the template. The most useful reports contain:

* the OpenHEMS version (add-on version or `pip show openhems`) and how it is installed (Home Assistant add-on, Docker, from source);
* your configuration with **secrets removed** (token, password, API keys);
* the relevant lines of the log, a few lines before and after the problem. Set `server.loglevel: debug` to get more details.

For a security problem, **don't open a public issue**: see [SECURITY.md](SECURITY.md).

## Development setup

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
git clone --recurse-submodules https://github.com/abriotde/openhems-sample.git
cd openhems-sample
uv sync
```

`--recurse-submodules` is needed: [EMHASS](https://github.com/davidusb-geek/emhass) is a git submodule in `src/openhems/emhass`, and `uv sync` installs it from there.

Run OpenHEMS with your own configuration:

```bash
uv run openhems --conf config/openhems.yaml
```

### Tests

No Home Assistant is needed: the tests start a fake Home Assistant (`tests/utils/fake_ha.py`) and fake Domoticz and Jeedom servers.

```bash
uv run pytest tests
```

Please add or update a test with every change of behaviour. A good test of a bug fix fails before the fix and passes after it.

### Code quality

The project is checked with [pylint](https://pylint.readthedocs.io/) and the goal is **10/10**:

```bash
uv run python scripts/pylint_test.py
```

The conventions are enforced by the configuration, so just run the command above:

* **Indentation:** tabs in `src/openhems/` (apart from the web interface), 4 spaces in `src/openhems/modules/web/`, `src/openhems/modules/persistence/` and `tests/`.
* **Names:** `snake_case` for variables, arguments, attributes, functions and methods; `PascalCase` for classes; `UPPER_CASE` for constants.
* **No `# pylint: disable=...` in the code** (except in the tests, and `wrong-import-position` where it is really needed). If pylint complains, please fix the code rather than silence the message. If you think a message is wrong, say so in the pull request.
* **Imports:** import `openhems.*` normally. Don't modify `sys.path`: the project is a regular Python package, installed by `uv sync`.
* **Exceptions:** don't write `except Exception`. Catch the exceptions you expect, or use `RECOVERABLE_ERRORS` (`openhems.modules.util`) where a failure must be logged without stopping OpenHEMS.
* **Docstrings:** every module, class and function has one.

## Submitting a change

1. Fork the repository and create a branch from `dev` (the integration branch; `main` contains the released versions).
2. Make your change, with tests, and check that `pytest` and pylint pass.
3. Add a line in `CHANGELOG.md`, under the next version (`ADD`, `MOD` or `FIX`).
4. Open a pull request against `dev` and describe *what* you changed and *why*. Small, focused pull requests are reviewed faster.

If you plan a big change (a new integration, a new strategy), please open a discussion first: we can agree on the design before you spend time on it.

## Project layout

| Folder | Content |
|--------|---------|
| `src/openhems/main.py`, `server.py` | Application start and the main loop |
| `src/openhems/modules/network/` | Model of the house (nodes, feeders) and the drivers: `driver/home_assistant_api.py`, `domoticz_api.py`, `jeedom_api.py` |
| `src/openhems/modules/energy_strategy/` | Strategies: offpeak, planner, emhass, annealing, nosell/nobuy, switchoff |
| `src/openhems/modules/arbiter/` | Resolves the requests of strategies, the only part that switches devices |
| `src/openhems/modules/contract/` | Electricity contracts and tariffs |
| `src/openhems/modules/web/` | Web interface (Streamlit) |
| `src/openhems/modules/persistence/` | History in SQLite |
| `tests/` | Tests and fake servers |
| `docs/` | Documentation (Sphinx, published on Read the Docs) |

Thank you for helping to make OpenHEMS better!
