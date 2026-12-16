<div align="center">
  <br>
  <img alt="OpenHomeSystem" src="https://openhomesystem.com/wp-content/uploads/2024/10/cropped-logo_openhomesystem_100.png">
  <h1>OpenHEMS</h1>
  <strong>Run your heavy appliances at the cheapest, greenest or sunniest time.<br>
  A simple, local, open-source Home Energy Management System for Home Assistant.</strong>
</div>

<p align="center">
  <a href="https://github.com/abriotde/openhems-sample/blob/main/LICENSE"><img alt="Licence" src="https://img.shields.io/github/license/abriotde/openhems-sample"></a>
  <a href="https://pypi.org/project/openhems/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/openhems"></a>
  <a href="https://pypi.org/project/openhems/"><img alt="Python versions" src="https://img.shields.io/pypi/pyversions/openhems"></a>
  <a href="https://github.com/abriotde/openhems-sample/releases"><img alt="GitHub release" src="https://img.shields.io/github/v/release/abriotde/openhems-sample"></a>
  <a href="https://github.com/abriotde/openhems-sample/actions"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/abriotde/openhems-sample/codecov.yml?branch=main"></a>
  <a href="https://codecov.io/github/abriotde/openhems-sample"><img alt="Coverage" src="https://codecov.io/github/abriotde/openhems-sample/branch/main/graph/badge.svg?token=4Y5ANTFLW7"></a>
  <a href="https://openhems.readthedocs.io/en/latest/"><img alt="Documentation" src="https://img.shields.io/readthedocs/openhems"></a>
  <a href="https://github.com/abriotde/openhems-addon"><img alt="Home Assistant add-on" src="https://img.shields.io/github/v/release/abriotde/openhems-addon?label=HA%20add-on"></a>
</p>

<p align="center">
  <a href="https://openhems.readthedocs.io/en/latest/"><img src="https://raw.githubusercontent.com/abriotde/openhems-sample/main/docs/images/Documentation_button.svg" alt="Documentation"></a>
  <a href="https://github.com/abriotde/openhems-sample/discussions"><img src="https://raw.githubusercontent.com/abriotde/openhems-sample/main/docs/images/Community_button.svg" alt="Community"></a>
  <a href="https://github.com/abriotde/openhems-sample/issues"><img src="https://raw.githubusercontent.com/abriotde/openhems-sample/main/docs/images/Issues_button.svg" alt="Issues"></a>
</p>

---

## What is OpenHEMS?

OpenHEMS decides **when** your flexible loads (car charger, washing machine, dishwasher, water heater, pool pump...) should run, and asks [Home Assistant](https://www.home-assistant.io/) to switch them on or off at the right time. Everything runs **locally**: your data stays at home.

You tell it *what* you want ("charge the car for 2 hours, ready by 7:00"), it finds *when*:

* **No solar panels?** Run your devices in off-peak hours, or in the cheapest slots of a variable tariff (Tempo, off-peak ranges, Sobry SoFlex, Frank Energie...).
* **With solar panels?** Use your own production first, avoid buying (or selling) electricity at a bad price, and need a smaller battery (usually the most expensive part).
* **Always:** never exceed your subscribed power, and respect priorities between devices.

![OpenHEMS dashboard in Home Assistant](docs/images/dashboard_openhems.png)

*Schedule a device from your Home Assistant dashboard (here "voiture", in French):*

![Scheduling a device](docs/images/dashboard_openhems_filled.png)

> **Status:** used in production at home, but still in active development. Feedback and bug reports are very welcome, see [Contributing](#contributing).

## Quick start

### Home Assistant OS (recommended)

1. In Home Assistant: **Settings → Add-ons → Add-on store → ⋮ → Repositories**, add `https://github.com/abriotde/openhems-addon`.
2. Install **OpenHEMS**, start it, and open its *web interface*.
3. Choose **Parameters** in the menu: add your grid sensor and your devices (a short [video in French](https://www.youtube.com/watch?v=1rb9n-XyTsM) shows the full setup).
4. Add a *web page* tile to your dashboard with the URL of the web interface plus `/?n=1`, for example `http://192.168.1.202:8000/?n=1`.

### From source (any Linux server)

Requires Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
git clone --recurse-submodules https://github.com/abriotde/openhems-sample.git
cd openhems-sample
uv sync
uv run openhems --conf config/openhems.yaml
```

The `--recurse-submodules` is needed: [EMHASS](https://github.com/davidusb-geek/emhass) is included as a git submodule.
Or install the released package: `pip install openhems`.

### A minimal configuration

A grid meter, one controllable device, and the off-peak strategy:

```yaml
api:
  url: http://homeassistant.local:8123/api
  long_lived_token: "<your Home Assistant long-lived access token>"
server:
  network: homeassistant
  strategies:
    - {class: offpeak, id: offpeak}
network:
  nodes:
    - id: linky
      class: PublicPowerGrid
      currentPower: sensor.grid_power        # Home Assistant entity
      maxPower: 6000                         # subscribed power (W)
      marginPower: 1000
      contract:
        class: generic
        hoursRanges: ["22h-6h"]              # off-peak hours
        defaultPrice: 0.1                    # price in off-peak (EUR/kWh)
        outRangePrice: 0.2                   # price otherwise
    - id: car
      class: switch
      currentPower: sensor.car_power
      isOn: switch.car
      maxPower: 2000
      priority: 50
      strategy: offpeak
```

More examples: [`config/openhems.yaml`](config/openhems.yaml), [`tests/data/`](tests/data) and the [configuration documentation](https://openhems.readthedocs.io/en/latest/configure.html).

## Features

**Strategies** (choose one per device)

| Strategy | Use it when... |
|----------|----------------|
| `offpeak` | You have off-peak hours or a variable tariff and no solar panels. Picks the cheapest slots, with an optional deadline. |
| `planner` | You want an explicit plan of when each scheduled device runs, over the next hours, using the contract prices. |
| `emhass` | You have solar panels and want an optimization using forecasts and AI ([EMHASS](https://emhass.readthedocs.io/en/latest/)). |
| `annealing` | You want an optimization of all devices by simulated annealing, computed locally. |
| `nosell` / `nobuy` / `ratiosellbuy` | You have solar panels and a fixed tariff: consume your production, or avoid buying. Uses very little CPU. |
| `switchoff` | Switch devices off (or on) during fixed hours: Wi-Fi box, pool pump, ventilation... |

**Contracts**: generic (several off-peak ranges), RTE Tempo, Heures Creuses, Tarif Bleu, Sobry SoFlex (EPEX Spot), Frank Energie.

**Safety and control**

* Never exceeds the maximum power: it deactivates devices in priority order to avoid a black-out.
* Priorities between devices, and a *deadline* for each scheduled device.
* A device can run "until a condition", for example until the car is charged to 80 %.
* Minimum-power and duration constraints per device.
* A history (SQLite) of power, prices and switching decisions: you can always see *what* was decided and *why*.
* Web interface in English and French, and a Home Assistant dashboard widget.

**Integrations**

* Home Assistant (stable).
* Domoticz and Jeedom: first drivers, tested with simulated servers only. **Beta-testers wanted!**

**Not yet** (contributions welcome): variable-power devices (solar router, wall-box), hybrid inverters, vehicle-to-grid, heat pumps, a learning strategy.

**What OpenHEMS is not:** it can't guarantee a reaction time, because it depends on your home automation network (the worst being Wi-Fi). It is provided under the GPL licence without warranty; for a guarantee, [contact us](mailto:contact@openhomesystem.com) about commercial support.

## How it works

OpenHEMS is **not** another home automation platform. It sits on top of your home automation system and only takes optimization decisions: Home Assistant talks to the devices, OpenHEMS decides when.

```
   +-------------------+  +-------------------+
   |  Internet         |  |  Home Assistant   |
   +-------------------+  +-------------------+
   | Weather forecast  |  | Solar production  |
   | Electricity prices|  | Battery status    |
   |                   |  | Home consumption  |
   +-------------------+  +-------------------+
              ┼─────────────────────┼
                           │ REST / API
                           ▼
                  +-------------------+
                  |     OpenHEMS      |
                  |-------------------|
                  | House model       |
                  | Forecast engine   |
                  | Optimization      |
                  | Scheduler         |
                  +-------------------+
                           │ REST / API
                           ▼
                   Home Assistant
                           │
          ┌────────────────┼────────────────┐
          ▼                ▼                ▼
      EV charger      Water heater     Dishwasher
```

Every 30 seconds (configurable), OpenHEMS:

1. reads the state of the house from Home Assistant;
2. retrieves forecasts and prices (solar production, weather, tariffs);
3. computes what to run now, according to the strategy chosen for each device;
4. sends the switch commands to Home Assistant, after checking the power limits;
5. waits, and starts again.

**Example:** at 11:30 the forecast predicts 5 kW of solar production around noon. Instead of starting the dishwasher immediately, OpenHEMS waits. At 12:15 the production is there: the dishwasher starts, then the car charger at 13:00, while the battery stays above its minimum charge.

Learn more in the [architecture documentation](https://openhems.readthedocs.io/en/latest/architecture.html).

## Documentation

* [Documentation](https://openhems.readthedocs.io/en/latest/): usage, installation, configuration of nodes and strategies.
* [Video: install and configure OpenHEMS](https://www.youtube.com/watch?v=1rb9n-XyTsM) (French).
* [Install Home Assistant](https://www.home-assistant.io/installation/linux) · [EMHASS documentation](https://emhass.readthedocs.io/en/latest/) (for the `emhass` strategy).
* [Changelog](CHANGELOG.md).

## Contributing

Every kind of help is welcome, you don't need to write code. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md):

* **Try it and tell us** what works or not, in the [discussions](https://github.com/abriotde/openhems-sample/discussions) or as an [issue](https://github.com/abriotde/openhems-sample/issues). Please include your version and the relevant lines of the log.
* **Beta-test** the Domoticz and Jeedom drivers, or a tariff of your country.
* **Improve the documentation** or the translations.
* **Add a contract** (tariff) or a strategy: see `src/openhems/modules/contract` and `src/openhems/modules/energy_strategy`.

Development setup:

```bash
git clone --recurse-submodules https://github.com/abriotde/openhems-sample.git
cd openhems-sample
uv sync
uv run pytest tests                  # unit tests, no Home Assistant needed (a fake one is provided)
uv run python scripts/pylint_test.py # code quality, the goal is 10/10
```

Code conventions: tabs for indentation in `src/`, `snake_case` names, and no `# pylint: disable` outside the tests. Details in [CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability see [SECURITY.md](SECURITY.md).

## Support the project

OpenHEMS is developed on free time by [OpenHomeSystem](https://openhomesystem.com/) and its community. If it saves you money, please consider supporting it:

<p>
  <a href="https://buymeacoffee.com/openhomesystem" target="_blank">
    <img src="https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png" alt="Buy Me A Coffee" height="41">
  </a>
</p>

Questions? Write to [contact@openhomesystem.com](mailto:contact@openhomesystem.com).

## License

GNU GPL v3 or later, see [LICENSE](LICENSE).
