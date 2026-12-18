"""
Represent device of home network
"""

from openhems.modules.contract import Contract
from openhems.modules.util import DangerousStateException
from .feeder import ConstFeeder
from .node import Node

class InOutNode(Node):
	"""
	It is electricity source, it may consume electricity over-production
	 if possible (Battery with MPPT or Sell on public-grid)
	param maxPower: positive value, max power we can consume at a time.
	param minPower: negative value if we can sell or ther is battery, 0 overwise.
	"""
	def __init__(self, nameid, current_power, *, max_power=2300, min_power=0, margin_power=0) -> None:
		# isAutoAdatative: bool, isControlable: bool, isModulable: bool, isCyclic: bool
		super().__init__(nameid, current_power, max_power)
		self.margin_power = margin_power
		self.min_power = min_power

	def respect_constraints(self, power=None):
		"""
		Check min/max constraints for power
		
		return bool: true if 'power' respects constraints
		"""
		if power is None:
			power = self._current_power.get_value()
		margin_power = self.margin_power.get_value()
		max_power = self.get_max_power()
		if max_power is not None and power+margin_power>max_power:
			self.network.logger.warning("Node %s is over maxPower (%s > %s)",
				self.id, power+margin_power, max_power)
			return False
		min_power = self.get_min_power()
		if min_power is not None and power-margin_power<min_power:
			self.network.logger.warning("Node %s is under minPower (%s < %s)",
				self.id, power-margin_power, self.min_power.get_value())
			return False
		return True

	def get_min_power(self):
		"""
		Return current minimal power
		"""
		return self.min_power.get_value()

	def get_margin_power(self):
		"""
		Return current margin power
		"""
		margin = self.margin_power.get_value()
		# self.network.logger.debug("MarginPower of Node %s is %s", self.id, margin)
		return margin

	# def _getSafetyLevel(self):
	# 	"""
	# 	Get a int value representing how safe is the current power value
	#
	# 	return int:
	# 		- 0: unsafe
	# 		- 1: respect constraints but shouldn't on next loop
	# 		- 2: respect constraints but could be out of constraints next loop
	# 		- 3: Safe values
	# 	"""
	# 	if not self.respectConstraints():
	# 		return 0
	# 	# _min, avg, _max = self._estimateNextPower()
	# 	# if not self.respectConstraints(avg):
	# 	# 	return 1
	# 	# if not (self.respectConstraints(_min) or self.respectConstraints(_max)):
	# 	# 	return 2
	# 	return 3

class PublicPowerGrid(InOutNode):
	"""
	This represent Public power grid. Just one should be possible.
	"""
	def __init__(self, nameid, current_power, max_power, min_power, *, margin_power,
	             contract=None, network_updater=None):
		super().__init__(nameid, current_power,
				   max_power=max_power, min_power=min_power, margin_power=margin_power)
		self.contract = Contract.get_contract(contract, network_updater.conf, network_updater)

	def __str__(self):
		return (f"PublicPowerGrid({self._current_power}, maxPower={self._max_power},"
			f" minPower={self.min_power}, marginPower={self.margin_power}, contract={self.contract})")

	def get_contract(self):
		"""
		Return the contract. Usefull to get specificities witch can imply on strategy.
		Like offpeak-hours, prices.
		"""
		return self.contract

	def update_energy(self, energy:float, duration:float, now=None):
		"""
		Fonction used only on Fake network to force publicpowergrid 
		to consume all over productions/consumptions.
		"""
		# TODO : check max/min power
		print("PublicPowerGrid.updateEnergy(",energy,", ",duration,")")
		del now
		power = energy/duration
		if power>self.get_max_power():
			self.network.logger.error(
				"Reach PublicPowerGrid max power : {%s} > {%s} ", power, self.get_max_power()
			)
			raise DangerousStateException(
				f"Reach PublicPowerGrid max power : {power} > {self.get_max_power()}",
				"OVER_CONSUMPTION"
			)
		if -self.get_min_power()>power:
			# raise DangerousStateException(
			# 	f"Reach PublicPowerGrid min power : {-self.getMinPower()} > {power}",
			# 	"OVER_CONSUMPTION"
			# )
			self.network.logger.error(
				"Reach PublicPowerGrid min power : {%s} > {%s} ", -self.get_min_power(), power
			)
		node = self._current_power
		if hasattr(node, '_current_power'):
			node.set_value(power)
		return 0

class SolarPanel(InOutNode):
	"""
	This represent photovoltaïc solar panels. 
	We can have many, but one can represent many solar panel.
	It depends of sensors number.
	"""
	# pylint: disable=too-many-arguments
	def __init__(self, nameid, current_power, max_power, *,
			module_model=None, inverter_model=None, tilt=45, azimuth=180,
			modules_per_string=1, strings_per_inverter=1, margin_power=None):
		if margin_power is None:
			margin_power = ConstFeeder(0)
		super().__init__(nameid, current_power,
				max_power=max_power, min_power=0, margin_power=margin_power)
		self.module_model = module_model
		self.inverter_model = inverter_model
		self.tilt = tilt
		self.azimuth = azimuth
		self.modules_per_string = modules_per_string
		self.strings_per_inverter = strings_per_inverter

	def get_max_power(self):
		"""
		get current maximum power = current power.
		value saved in maxPower, is the theorical maxPower (usefull to know efficiency).
		But in fact even if we ask more power, solar panels can't give us more.
		"""
		return self._current_power.get_value()

	def __str__(self):
		return (f"SolarPanel({self._current_power}, {self._max_power},"
		f" moduleModel={self.module_model}, inverterModel={self.inverter_model},"
		f" tilt={self.tilt}, azimuth={self.azimuth},"
		f" modulesPerString={self.modules_per_string},"
		f"stringsPerInverter={self.strings_per_inverter})")
	def __repr__(self):
		return str(self)

class Battery(InOutNode):
	"""
	This represent battery.
	"""
	# pylint: disable=too-many-arguments
	def __init__(self, nameid, capacity, current_power, *, max_power_in=None,
			max_power_out=None, efficiency_in:float=0.95, efficiency_out:float=0.95,
			target_level:float=0.70,
			current_level=None, low_level:float=0.20, high_level:float=0.80):
		if max_power_in is None:
			max_power_in = ConstFeeder(2300) # a standard electrical outlet
		if max_power_out is None:
			max_power_out = ConstFeeder(-1*max_power_in.get_value())
		super().__init__(nameid, current_power, max_power=max_power_in,
			min_power=max_power_out, margin_power=ConstFeeder(0))
		self.is_controlable = True
		self.is_modulable = True
		self.capacity = capacity
		self.current_level = current_level
		self.low_level = low_level
		self.high_level = high_level
		self.target_level = target_level
		self.efficiency_in = efficiency_in
		self.efficiency_out = efficiency_out

	def get_capacity(self):
		"""
		Get battery max capacity.
		"""
		return self.capacity.get_value()

	def get_level(self):
		"""
		Get battery level.
		"""
		return self.current_level.get_value()

	def __str__(self):
		return (f"Battery(capacity={self.capacity}, currentPower={self._current_power},"
			f" maxPowerIn={self._max_power}, maxPowerOut={self.min_power},"
			f" efficiencyIn={self.efficiency_in}, level={self.current_level},"
			f" lowLevel={self.low_level}, highLevel={self.high_level})")

	def __repr__(self):
		return str(self)


class FakeBattery(Battery):
	"""
	This represent a fake battery. It is usefull for test or simulation.
	"""
	# pylint: disable=too-many-arguments
	def __init__(self, nameid, capacity, current_power, *, max_power_in=None,
			max_power_out=None, efficiency_in:float=0.95, efficiency_out:float=0.95,
			target_level:float=0.70,
			current_level=None, low_level:float=0.20, high_level:float=0.80):
		super().__init__(nameid, capacity, current_power,
			max_power_in=max_power_in, max_power_out=max_power_out,
			efficiency_in=efficiency_in, efficiency_out=efficiency_out,
			target_level=target_level,
			current_level=current_level, low_level=low_level, high_level=high_level)
		self._max_energy_stored = capacity.get_value()
		self._energy_stored = self._max_energy_stored * 0.50


	def get_level(self):
		"""
		Get battery level.
		"""
		return self._energy_stored/self._max_energy_stored*100

	def update_energy(self, energy:float, duration:float, now=None):
		"""
		At each cycle, we will set how mutch power we want to store/give back.
		energy : energy we want to store (positive) or give back (negative)
		"""
		del now
		in_power = energy/duration
		overdemand = 0
		if in_power>self.get_max_power():
			e = self.get_max_power()*duration
			overdemand = energy - e
			energy = e
		elif in_power<self.get_min_power():
			e = self.get_min_power()*duration
			overdemand = energy - e
			energy = e
		if energy>0:
			# We store energy, we have to take care of efficiency
			loss_coef = self.efficiency_in
		else:
			# We give back energy, we have to take care of efficiency
			loss_coef = self.efficiency_out
		self._energy_stored += energy * loss_coef
		if self._energy_stored>self._max_energy_stored:
			overdemand += self._energy_stored - self._max_energy_stored
			self._energy_stored = self._max_energy_stored
		elif self._energy_stored<0:
			overdemand += self._energy_stored
			self._energy_stored = 0
		return overdemand



# class CarCharger(Switch):
# class WaterHeater(InOutNode):
