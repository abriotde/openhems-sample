
Configuration
=============

Prerequisites
-------------

* A HomeAssistant server accessible on a web browser (usually on port 8123).

* An OpenHEMS server accessible on a web browser (usually on port 8000).

In this page, we will consider OpenHEMS url to be http://192.168.1.202:8000/. But the IP address can be different in your case. In Home-AssistantOS, it's displayed in url bar of the web browser when you click on "web interface" button on OpenHEMS add-on (in the store).

If you bought the [OpenHEMS server on OpenHomeSystem](https://openhomesystem.com/product/openhems-server/)  and plug it, it should be available from local network on http://192.168.1.202:8123/ and http://192.168.1.202:8000/.

Configure HomeAssistant
-----------------------

Open HomeAssistant on a web browser. If it's first time it will ask you some informations about your house and will create an admin account. Please keep preciously the login/password.
You can find many tutorial on the web, but let's resume it as :


In `Parameters`/`Devices and services` click `Add an integration` and add all the devices you want.


In `Parameters`/`Dashboards`, you can click `Add a Dashboard` to add 2 dashboard.

* `Default Dashboard` to have a complete dashboard with all your devices watever you configured.

* `Dashboard` witch will be the main. In it we will add the OpenHEMS widget. Add a component `web page` and set the url to "http://192.168.1.202:8000/?n=1". This is the OpenHEMS component to schedule devices.

.. |Widget of OpenHEMS| image:: images/widget_OpenHEMS.png
  :alt: Widget of OpenHEMS

If OpenHEMS is not installed as add-on of Home-AssistantOS, you will need to generate an Home-Assistant long_lived_token in Menu: User profile / Security / long lived token / Create token. Save it preciously, it's like a password for OpenHEMS access.



Configure OpenHEMS with web interface
-------------------------------------

Open the web interface of OpenHEMS (http://192.168.1.202:8000/) and click on "Configuration" menu.  Should be on http://192.168.1.202:8000/Configuration. You can edit it manually, as yaml file. But a good way is to use the helper to start. The helper will not configure it perfectly but aprroximatively.
There is too an exemple on [repository](https://raw.githubusercontent.com/abriotde/openhems-sample/refs/heads/main/config/openhems.yaml).
To have more informations about fields, see below at paragraph "Configure OpenHEMS with YAML file".
"Strategies" and ""network" must be set and are quite difficult to set.

There is a video, in french, to show how to configure OpenHEMS with web interface. You can find it on [Youtube](https://www.youtube.com/watch?v=1rb9n-XyTsM).

.. |Configuration GUI of OpenHEMS| image:: images/GUI_configuration_OpenHEMS.png
  :alt: Configuration GUI of OpenHEMS

Configure OpenHEMS with YAML file
---------------------------------

OpenHEMS configuration is saved in [YAML](https://en.wikipedia.org/wiki/YAML) file : "config/openhems.yaml". 

You can edit it directly on the server if you have access and you know what you do. Before editing it, think to backup it. In that case, you can use Default YAML configuration, on default/node, there is all available node types and theire configurations.

If you do not set a configuration field on the YAML file or you let it empty on the web UI, it will be fill with default value. Usually it's the best choice. But some must be set. If you set an incorrect value, in can crash OpenHEMS. It's why we recommand to use Web editor, it avoid most errors and did a backup automaticaly.

Default YAML configuration file can be seen on [Github](https://github.com/abriotde/openhems-sample/blob/main/data/openhems_default.yaml).

After editing the configuration, save it and restart OpenHEMS server. 

To restart the server, the easiest way is to unplug/plug the server. Overwise, an advanced way , is to run `systemctl restart openhems.service` on the terminal, or `docker restrat openhems`.


For all, the timeslot (offpeak-hours) are specified like this: : an array of time slots configuration. Each time slot configuration is a list of : The start time, the end time and the cost. Each unspecified timeslot are fill with the 'outrangeCost' defined in the 'contract' further. Times are defined like this : "10h" or "10h00" or "10:00:00". I hope you understand. We allow to link time start and time end with a dot "-".

Example are easier to understand :

* *[["22h-6h", 0.15], ["12h15", "16:15:33", 0.17]]* : From 22h to 6h (exclude), we pay 0.15/KWh, from 6h to 12h15, we pay offrange cost (define further in contract), from 12h 15min to 16h 15min 33s, we pay 0.17, from 

NB: for optimizations, the currency as no importance. It doesn't matter if it's $0.17, or 0.17cts or 0.17€. What is important is to keep the ratio beetwen one range and the other. I mean, if 2 hours at 2000 W at midnght cost 0.10 and 1 hour at 2000 W cost 0.20 at midday, its the same price. But if prices where 10 and 20 the result would be the same.

Api
~~~

This section is used to configure access to Home-Assistant API. It's is very important to feel-in it correctly but on Home-AssistantOS, do not fill it.

* *url* : HTTP url for Home-Assistant API. usually it should be http://127.0.0.1:8123/api

* *long_lived_token*: It's a Home-Assistant token (a long password) to generate on Home-Assistant web page : Menu: User profile / Security / long lived token / Create token.

* *ssl_certificate* : A file path to the SSL certificate. For the moment it's not corectly managed


Driver
~~~~~~

Sometimes we can get more informations about consumption with API. There is driver to get some informations.
In France, if your Linky does not give the instantaneous power (TIC). OpenHEMS can reads your consumption of the previous days from `Conso API <https://conso.boris.sh/>`_ (free) to forecast the consumption of the house::

  driver: {class: france_linky, version: 2.0, conso_token: XXX, conso_prm: "12345678901234"}

* *class*: `france_linky` (the only driver for the moment). Other countries could be added in `openhems/modules/planner/driver`.

* *version*: version of the API of the driver (2.0 : Enedis "Mesure synchrone v2").

* *conso_token*: create it on https://conso.boris.sh/ (you log in to your Enedis account and allow the sharing).

* *conso_prm*: the PRM of your meter (14 digits, between quotes).

Also enable "Enregistrement de la consommation horaire" and "Collecte de ma consommation horaire" on https://mon-compte-particulier.enedis.fr/enregistrement-collecte-donnees. The grid node can then have no *currentPower*, but OpenHEMS can't see the real power of the house: it can't protect from exceeding the subscribed power, nor detect a solar surplus. Data are available the day after, around 8h, and requested at most once a day. The configuration assistant proposes these settings.

Server
~~~~~~

This informations are very technical. Let it empty if you don't know what to set. Default should be good enough for most.

* *htmlRoot* : "Root location of web server."

* *inDocker* : "True if OpenHEMS run in docker."

* *port* : Web server port for listening.

* *logformat* : Format for log on OpenHEMS # for custom configuration see https://docs.python.org/3/library/logging.html#logrecord-attributes

* *logfile* : "Log file path"

* *loglevel* : "Log level, (critical, error, warning, info, debug)"

* *loopDelay* : Interval beetween 2 OpenHEMS loop in seconds. Less is better for reaction, but use more power.

* *db* : History of OpenHEMS, recorded in a SQLite database (tables `sample` for the power of each node, `price` for the electricity prices, `event` for the switching decisions with the strategy who asked and why):

  * *enabled* : `true` by default. If the database can't be opened, OpenHEMS logs an error and runs without history.
  * *path* : Database file. By default `openhems.sqlite3` next to the main configuration file (Use a persistent folder with Docker).
  * *loopDelay* : Seconds between two records of power and prices (120 by default). Decisions are recorded as they happen.
  * *retentionDays* : Older power, prices and decisions are deleted (365 by default, 0 to keep all).
  * *maxSizeMB* : Maximum size of the database (200 by default, 0 for no limit). Over it, the oldest history is deleted, so the history is a rolling one and never fills the disk. As a guide, 6 nodes recorded every 2 minutes need about 110 MB per year.

* *network* : Should be `homeassistant` as it is the only available untill now. There is to `fake` but it's for very special purposes.

* *strategies* : This is a very important choice as it will the way we choice to consume power. The order matters: when two strategies disagree about the same device, the first one wins (The arbiter then switches devices by priority, within the power margin). Availables are:


Strategies
~~~~~~~~~~

Strategies define when and how OpenHEMS will start and stop devices.

On the dashboard, a device can be programmed in different ways:

* *A duration* : run during this time.
* *A number of kWh* : run until the device has consumed this energy, measured with its `currentPower`. The time needed is estimated with its `maxPower`.
* *A cycle* : for devices which stop by themselves (washing machine, dishwasher). The cycle is finished when the device has consumed no more than a threshold during a configured time. The time is `idleDelay`, in minutes, set on the device in `openhems.yaml` (10 by default). The threshold is `idlePower`, the power the device consumes when it does nothing. Set it on the device in `openhems.yaml` (5 W by default: raise it for a device with a bigger standby consumption, lower it for a device which works with very little power, like a small battery charger). Strategies don't switch off the device before the end of its cycle (safety still does: over-load, constraints). The estimated duration is used to choose when to start.
* *The cheapest periods or solar surplus* : run whenever the price is the lowest of the next 24 hours (off-peak hours for dynamic contracts) or there is solar surplus, until cancelled or until the given time. Available with the `planner` strategy, and with `offpeak` (off-peak hours only, without surplus).

offpeak
_______

This will switch on devices only during offpeak hours. If you set a deadline (timeout) to a device, it will choice the range with lowest price. This strategy is usefull when you have no solar panels. You can set many different range with as many cost you need.

planner
_______

Plans when to run each scheduled device to pay the least, then follows the plan. It works for any contract (off-peak hours, Tempo, several prices in the day) and with or without solar panels, and needs nothing external (no EMHASS, no Internet).

For each scheduled device (duration and optional deadline), it chooses the cheapest time slots which finish before the deadline, and:

* A device without deadline waits for the cheapest slots in the next *horizonHours*.
* Solar production not used by the other consumers is considered as costing only the sell price, so sunny hours are chosen first. The solar production and the other consumptions are forecast from the history recorded by OpenHEMS (see *db*) : the first days, there is no solar forecast.
* Devices are planned by priority and the plan never asks more than the grid can supply (power of the `PublicPowerGrid` minus its margin).
* The `minDurationOn` constraint of a device is respected : it runs in blocks of at least this duration.
* If the deadline is too close to finish, the planner plans every slot it can, and warns.

The plan is built again when a device is scheduled or its duration changes, and every *freq* minutes. The log tells the plan (`Plan 'car' ...`), and each planning is recorded in the history (table `optimization_run`).

Parameters:

* *freq* : Minutes between two plannings (default 15).

* *slot* : Minutes of a time slot (default 30).

* *horizonHours* : How far the planner looks (default 24).

* *startPenalty* : Cost of a start, so that the plan is not cut in many short runs (default 0.001).

* *historyDays* : Days of history used for forecasts (default 7).

* *surplus* : React to the real solar surplus, on top of the plan (default False). See below.

* *surplusDelay* : Seconds the surplus must last before starting a device, and must be missing before stopping it (default 120).

With `surplus: true`, a scheduled device can also run outside of its planned slots. Each loop, OpenHEMS looks at the power exported to the grid (negative `currentPower` of the `PublicPowerGrid`, never more than the production of the solar panels if they are declared), and there is enough surplus for a device if:

* *surplusPower* is set on the device: the surplus is at least this number of Watts.
* Else, the surplus covers all the power of the device (`maxPower` to start it, its current power once on).
* Else, the surplus covers enough of it for the run to cost no more than in the cheapest hours before the deadline. The covered part costs the sell price, the rest the buy price, over the remaining duration. Example: 0.20 in peak hours, 0.10 in off-peak hours, nothing earned by selling: a 2000 W device starts from 1000 W of surplus.

Devices start one at a time, by priority. When a device stops running on surplus, what is left of its duration is planned again.

swithoff
________

Use it if you want to swith on/off some devices at precise time each day.

Usually it's usefull as a second strategy for some specific cases. It's not the most usefull.

Parameters:

* *offhours* : You will specified the time slot when the device will be off. Pay attention, it will switch off at the begenning of the time slot if it was on, and then do not touch it. If you switch on it after, it will stay on. If device was off, it won't switch on it at the end considering it's you choice.

* *reverse* : If True, it will swith on during the timeslot. It's not the same think as specified the opposite time slot.

* *offconditions* : (default False)


emhass
______

Use it if you have solar-panels especially if you have too offpeak-hours. There is lots of optionnal parameters. A limitation is that it can have only two differents price range in the day. Those parameters are those from config_emhass.yaml from EMHASS project, please refer to the [documentation](https://emhass.readthedocs.io/en/latest/differences.html) incase of doubt.

* *freq* : Frequency when emhass analyzis is done. Must be greater than 'loopDelay' parameter

* *days_to_retrieve* : How many days in history, emhass analyze to guess furur roduction/consumption.

* *method_ts_round* : Method to arroud values

* *delta_forecast* : Delta forecast

* *weather_forecast_method* : Wether forecast method

* *prod_sell_price* : "Price yousell your electricity to public power grid"

* *set_total_pv_sell* : ""

* *lp_solver* : "Algorythm used to solve"

* *lp_solver_path* : "path for the algorythm witch is used to solve"

* *set_nocharge_from_grid* : ""

* *set_nodischarge_to_grid* : ""

* *set_battery_dynamic* : ""

* *battery_dynamic_max* : ""

* *battery_dynamic_min* : ""

nosell
______

This is named too *nobuy* or *ratiosellbuy*. In fact, these are the same principle: start and stop devices only base on electricity production and consumption and the device consumption.

This strategy is usefull if you have solar panel and you have a fixed price from public power grid. It can be used if for other reason if you don't want to avoid sell or buy electricity (to test your autonomy level for instance). Attention, even in nosell or nobuy, and good parameters, you will sell and buy due to the reaction time. An advantage of this strategy is that it is consum few CPU ressources compare to over solutions for solar-panels.

The pseudo-algorithme is

* Start the device when production > consommation + ratio * consommationDevice & add a ratio*margin for safety

* Stop a device if production < consommation - (1-ratio) * consommationDevice & add a ratio*margin for safety

If ratio==-1 we could never sell electricity (If there is enough device consumption and the cycle duration is enough quick).

If ratio==1 we could never buy electricity (If produce enough and the cycle duration is enough quick).

So, parameters are

* *ratio* : This define how much we would like to sell/buy electricity from public grid. This number doesn't correspond to a meaning. You can set outside range [-1,1] but it is probably useless.

* *margin* : This define a margin to avoid sell/buy electricity. Considering, that a device can start/stop before the OpenHEMS react. So margin could be roughly the max consumption of a device for a good safety, but usually far less is enough.

* cycleDuration : This is the number of cycle during witch previous assertions have to be right to start/stop the device. If you set it to 1, it will be very reactive but it could be not enough time to have a good estimation of the stability. Risk of "Yo-yo effect".

* refCoefficient : This is the sum of an abtract coefficient witch will let act even if cycleDuration is not reached. It will avoid to wait to long id there is a good over-production. To have and idea of that coefficient, have a look to logs and search "SolarNoSellStrategy: coef". If you see "coef+" it's to start device. If you see "coef-" it's to stop it.

You should make your own test to adapt parameters to your needs. cycleDuration and refCoefficient are a little bit tricky to set so start with default values.


Network
~~~~~~~

Here you set your network. This is very important you  update it when you have new devices.

For this part, value can be a `recoverable value` notice with an asterisk, in that case the value can be:

* A number if it is a static value that will never change. It can be so if value really never change or it can be a solution if you have no sensor for it.

* A Home-Assistant complete `entity ID` witch you can get on Home-Assistant dashboard. To do so, click on the device line you want to get on the dashboard. You will get a popup window, on top right, click on parameter buttons and copy complete `entity ID` (Click on the icon, will copy it).

Add as many line like bellow for all electrical source. Usually there is the public grid and/or solar panel

This is a list of "nodes". We detail it on ::doc:`configure_nodes` but here is the common part of nodes attributes.

* *id* : A name witch can be what you want without special caracters.

* *class* : It is sensor type. This define if it's a public power grid, battery, solar panel...

* *currentPower* * : This is the currrent power delivered

* *maxPower* * : This is the maximum power we can get from that source.

* *minPower* * : This is the minimal power we can get. Usually 0, but it can be negative if it can act as a battery.

* *powerMargin* : This is the margin to maxPower and minPower we should not go above as a security. Prevents oscillations and measurement inaccuracies due to treat delay.

* *currentPower* * : This is the currrent power delivered. This should be an home-assistant ID.

* *maxPower* * : This is the maximum power we can get from that source. This is used to compute margins.

The class attribute define some extra possibles attributes. Available classes are :

* *publicpowergrid* : The public power grid : Most of us have one and only one. In this a important field is the contract witch define prices.

* *solarpanel* : The solar panels, but if you have a wind turbine, define it as "solarpanel" should work well.

* *battery* : The battery.

* *switch* : This is the standard class for all electrical appliance witch can be switch on and off (pump, car charger).


Localization
~~~~~~~~~~~~

This section contains sensitive informations. We suggest you to set apprioximative informations (Few miles margin should be enough).


* *latitude* : The home lattitude (usefull for solar-panel and wether predictions)

* *longitude* : The home longitude (usefull for solar-panel and wether predictions)

* *altitude* : The home altitude (usefull for solar-panel)

* *timeZone* : Time-Zone : "Your TZ identifier in https://en.wikipedia.org/wiki/List_of_tz_database_time_zones#List

* *language* : Language abbreviation ('fr' for french, 'en' to english)


To configure your file, you can start with a working file like https://github.com/abriotde/openhems-sample/blob/main/config/openhems.yaml.

NB: In default YAML configuration file, witch can be seen on [Github](https://github.com/abriotde/openhems-sample/blob/main/data/openhems_default.yaml), there is a default section witch define what can be set precisely under network and strategy field. It can be used sometime but it's difficult 
