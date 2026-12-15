"""
This module aim to abstract home network of connected devices.
It is used to know devices and to switch on/off them.
"""

from typing import Final
import copy
from openhems.modules.util.notification_manager import NotificationManager
from openhems.modules.arbiter import Arbiter
from .node import Node
from .outnode import OutNode, Switch
from .inoutnode import (
	InOutNode, PublicPowerGrid, SolarPanel, Battery
)
from .homestate_updater import HomeStateUpdater

POWER_MARGIN: Final[int] = 10 # Margin of power consumption for security

# pylint: disable=too-many-public-methods
class Network:
	"""
	This class aim to abstract home network of connected devices.
	It is used to know devices and to switch on/off them.
	"""
	def print(self, printer=None):
		"""
		Print Network as human readable string
		"""
		if printer is None:
			printer = print
		printer("Network(")
		printer(" IN : ")
		for elem in self.get_all("inout"):
			printer("  - "+str(elem))
		printer(" OUT : ")
		for elem in self.get_all("out"):
			printer("  - "+str(elem))
		printer(")")

	def __init__(self, logger, network_updater, nodes_conf, server=None):
		self.network_updater: HomeStateUpdater = None
		self.nodes = []
		self.notification_manager = None
		self._filtered_nodes_cache = {} # List of nodes by categories
		self.logger = logger
		self._loop_nb = 0 # used for cache (if loopNb didn't move, get from cache)
		self._loop_nb_margin_power_on = -1
		self._margin_power_on = -1
		self.server = server
		# The only one which gives orders to devices (strategies send requests).
		self.arbiter = Arbiter(self, logger)
		self.add_network_updater(network_updater, nodes_conf)

	def get_cycle_id(self):
		"""
		Return the refresh Id of the network.
		"""
		if self.server is None:
			return -1
		return self.server.get_cycle_id()

	def add_network_updater(self, network_updater: HomeStateUpdater, nodes_conf):
		"""
		Add a networkUpdater (HomeStateUpdater) with is required.
		"""
		# print("addNetworkUpdater()")
		network_updater.init_network(self)
		self.network_updater = network_updater
		network_updater.get_nodes(nodes_conf)
		self.notification_manager = NotificationManager(self.network_updater)
		self.print(self.logger.info)

	def get_warning_messages(self):
		"""
		Return a list of important problems during initializing Network.
		"""
		return self.network_updater.warning_messages

	def get_schedule(self):
		"""
		Return scheduled planning.
		"""
		schedule = {}
		for node in self.get_all("out"):
			myid = node.id
			sc = node.get_schedule()
			schedule[myid] = sc
		return schedule

	def add_node(self, elem: Node) -> Node:
		"""
		Add a node.
		"""
		elem.network = self
		self.nodes.append(elem)
		self._filtered_nodes_cache = {}
		return elem

	def get_current_power(self, filter_id="inout"):
		"""
		Get current power consumption by all network.
		"""
		global_power = 0
		for elem in self.get_all(filter_id):
			global_power += elem.get_current_power()
		return global_power

	def _get_all(self, filter_id, elem_filter=None):
		"""
		Return Out nodes, filtered by strategy=strategyId if set.
		!!! WARNING !!! filterId and elemFilter must be bijectiv (one-to-one)
		"""
		out = self._filtered_nodes_cache.get(filter_id, None)
		if out is None:
			if elem_filter is None:
				filters = {
					"inout" : (lambda x: isinstance(x, InOutNode)),
					"out" : (lambda x: isinstance(x, OutNode)),
					"switch" : (lambda x: isinstance(x, Switch)),
					"publicpowergrid" : (lambda x: isinstance(x, PublicPowerGrid)),
					"battery" : (lambda x: isinstance(x, Battery)),
					"solarpanel" : (lambda x: isinstance(x, SolarPanel)),
				}
				elem_filter = filters.get(filter_id, None)
			if elem_filter is not None:
				out = list(filter(elem_filter, self.nodes))
				if filter_id=="switch":
					out.sort(
						reverse=True, key=lambda x:x.get_priority()
					)
			elif filter_id=="":
				out = self.nodes
			else:
				self.logger.error("Network.getAll() : unknown filterId '%s'",
					 filter_id)
				out = None
			self._filtered_nodes_cache[filter_id] = out
		return out

	def get_all(self, filter_id: str):
		"""
		Same as private _getAll() except that we can't set custom elemFilter
		 to avoid incoherence between elemFilter AND filterId
		"""
		return self._get_all(filter_id)

	def _sum_nodes_values(self, filter_id, default_filter, function):
		"""
		Sum all values from nodes (filtered by filterId).
		"""
		if filter_id is None:
			filter_id = default_filter
		global_power= 0
		for elem in self._get_all(filter_id):
			global_power += function(elem)
		return global_power

	def get_max_power_production(self, filter_id=None):
		"""
		Get current maximum power consumption possible.
		It's instant max-power
		- For solar panel, max-power = current-power.
		- For public power grid, it's usually a constant.
		"""
		return self._sum_nodes_values(filter_id, "inout", (lambda x: x.get_max_power()))

	def get_max_power_consumption(self):
		"""
		Return how much the network could consume if all devices switched on consume at there max.
		But we don't have all real nodes we must
		- Add global power consumption
		- Add nodes maxPower and substract there currentPower (count in global power)
		"""
		global_power = self.get_current_power()
		for elem in self.get_all("out"):
			if elem.is_on():
				global_power += elem.get_max_power() - elem.get_current_power()
		return global_power

	def get_min_power(self, filter_id=None):
		"""
		Get current minimum power consumption possible.
		0 mean, we can't give back power to network grid.
		"""
		return self._sum_nodes_values(filter_id, "inout", (lambda x: x.get_min_power()))

	def get_margin_power(self, filter_id=None):
		"""
		Return margin power
		(Power to keep before considering extrem value)
		"""
		if filter_id is None:
			filter_id = "inout"
		vals = [x.get_margin_power() for x in self.get_all(filter_id)]
		return 0 if not vals else max(vals)

	def get_margin_power_on(self):
		"""
		Get how many power we can add safely
		"""
		if self._loop_nb_margin_power_on != self._loop_nb:
			# The maximum production before black-out
			max_power_p = self.get_max_power_production()
			# The consumption if every switched on devices consume at max capability
			current_power = self.get_current_power()
			max_power_c = self.get_max_power_consumption()
			margin_power = self.get_margin_power()
			margin_a = max_power_p-(current_power+margin_power)
			margin_b = max_power_p-max_power_c # Maybe is it too safe?
			self._margin_power_on = min(margin_a, margin_b)
			self._loop_nb_margin_power_on = self._loop_nb
		return self._margin_power_on

	def reserve_margin_power_on(self, power):
		"""
		Reduce the margin power for the rest of the cycle, after a device has been switched on:
		its consumption is not yet visible on sensors.
		"""
		self._margin_power_on = self.get_margin_power_on() - power

	def get_margin_power_off(self):
		"""
		Get how many power we can remove safely (Case we do not want to over produce)
		"""
		min_power = self.get_min_power()
		current_power = self.get_current_power()
		margin_power = self.get_margin_power()
		margin_power_off = (current_power-margin_power)-min_power
		if margin_power_off<0: # Need to switch on some elements
			while margin_power_off<0:
				for elem in self.get_all("out"):
					if elem.is_switchable() and not elem.is_on():
						if self.arbiter.force(elem, True, "network", "Missing consumption"):
							margin_power_off += elem.max_power
							# Not safe, should we use minPower or avgPower... TODO?
			return 0
		return margin_power_off

	def notify(self, message:str):
		"""
		Send a notification using the appropriate way 
		(Only push to HomeAssistant for the moment).
		"""
		self.logger.info("Network.notify(%s)", message)
		self.notification_manager.notify(message)

	def switch_off_all(self):
		"""
		Switch of all connected devices.
		"""
		self.logger.info("Network.switchOffAll()")
		# self.print(logger.info)
		# marginPower = self.getCurrentPower()
		# self.print(logger.info)
		ok = True
		for elem in self.get_all("out"):
			if elem.is_switchable() and self.arbiter.force(elem, False, "network", "Switch off all"):
				self.logger.warning("Fail to switch off '%s'",elem.id)
				ok = False
		return ok

	def update_states(self):
		"""
		Update network state using the NetworkUpdater
		"""
		self._loop_nb += 1
		self.network_updater.update_network()

	def is_grid_source_on(self):
		"""
		Return true if grid source is available (even if no power is used)
		"""
		return self.get_all("publicpowergrid") != []

	def get_battery(self) -> Battery:
		"""
		Return a battery representing the sum of all battery.
		"""
		batteries = self.get_all("battery")
		l = len(batteries)
		if l<1:
			return Battery("fakeBattery", 0, 0)
		if l==1:
			return batteries[0]
		# TODO
		bat = copy.copy(batteries[0])
		bat.set_id(batteries[0].id + "_sum")
		return bat

	def get_nodes_for_strategy(self, strategy_id):
		"""
		Return list of nodes for a strategy
		"""
		# self.logger.debug("getNodesForStrategy(%s)", strategyId)
		key = "strategy_"+strategy_id
		nodes = self._filtered_nodes_cache.get(key, None)
		if nodes is None:
			# self.logger.debug("getNodesForStrategy() : generate cache")
			nodes = []
			for node in self.get_all("switch"):
				strategy = node.get_strategy_id()
				if strategy is None or strategy==strategy_id:
					nodes.append(node)
			self._filtered_nodes_cache[key] = nodes
			# self.logger.debug("getNodesForStrategy(%s) = %s", strategyId, nodes)
		return nodes

	def get_hours_ranges(self):
		"""
		Return a concatenation of all offpeak ours off sources.
		"""
		offpeakhours = []
		nb = 0
		for elem in self.get_all("publicpowergrid"):
			offpeakhours = elem.get_contract().get_hours_ranges()
			nb += 1
		if nb==0:
			self.logger.warning("No PublicPowerGrid on the network.")
		return offpeakhours

	def get_price(self, now=None, attime=None):
		"""
		Estimate what should be the electricity cost at a Time.
		If time is None, set to now
		return : float: cost
		 (should be allways the same so never mind for comparaison)
		"""
		cost = 0
		for elem in self.get_all("publicpowergrid"):
			cost = elem.get_contract().get_price(now, attime)
			return cost
		return cost

	def get_known_price_until(self, now=None):
		"""
		Return: the datetime until which electricity prices are known (not estimated),
		 None if they are always known (fixed prices, off-peak ranges).
		"""
		known = None
		for elem in self.get_all("publicpowergrid"):
			until = elem.get_contract().get_known_until(now)
			if until is not None and (known is None or until<known):
				known = until
		return known

	def get_sell_price(self, now=None, attime=None):
		"""
		Estimate what should be the electricity sell cost at a Time.
		If time is None, set to now"
		"""
		cost = 0
		for elem in self.get_all("publicpowergrid"):
			cost = elem.get_contract().get_sell_price(now, attime)
			return cost
		return cost

	def get_time(self) -> int:
		"""
		Get current time
		"""
		return self.server.get_time()

	def list_components(self):
		"""
		Return a list of all components in the network.
		"""
		return self.network_updater.list_components()

	def get_publicpowergrid(self):
		"""
		Shortcut to get publicpowergrid as we should have just one.
		"""
		nodes = self.get_all("publicpowergrid")
		if len(nodes)>=1:
			return nodes[0]
		return None


	def __str__(self):
		out = "Network(\n"
		out += " IN : \n"
		for elem in self.get_all("inout"):
			out += "  - "+str(elem)+"\n"
		out += " OUT : \n"
		for elem in self.get_all("out"):
			out += "  - "+str(elem)+"\n"
		out += "\n)"
		return out
