"""
Super class for all EnergyStrategy modules

List of todo list to integrate a strategy
- Implemented : Implement main functions inherit from EnergyStrategy:
   at least __init__() and updateNetwork() (or eval and apply)
- Call : Call constructor in server.py
- Conf : Configure it in openhems_default.py
- TestAuto : Add unittest in test_xxx_strategy.py.
- RunOk : Unitest do not test all, if run ok, all seam really ok.
- InProd : If it's tested in a real house.

#DONE: Implemented - Call - Conf - TestAuto - RunOk - InProd
"""

import logging
import datetime
from openhems.modules.network import (
	Network, Switch, FeedbackSwitch
)

class DefaultDeferrable:
	"""
	Class to manage a deferrable device
	"""
	def __init__(self, node, durationInSecs:int):
		self.node = node
		self.durationInSecs = durationInSecs

	def getDuration(self):
		"""
		return the duration of the deferrable device
		"""
		return self.durationInSecs

	def setDuration(self, durationInSecs:int):
		"""
		Set the duration of the deferrable device
		"""
		self.durationInSecs = durationInSecs

class EnergyStrategy:
	"""
	Super class for all EnergyStrategy modules
	"""
	def  __init__(self, strategyId:str, network:Network,
	              logger=None, evalFrequency:int=60):
		if logger is None:
			logger = logging.getLogger(__name__)
		self.logger = logger
		self.strategyId = strategyId
		self.network = network
		self.evalFrequence = datetime.timedelta(minutes=evalFrequency)
		self.nextEvalDate = None # Evaluate at the first check()
		self.evalTime = None # Time of the evaluation in progress (Can be a simulated time)
		self.deferables = {}
		self.deferablesKeys = []
		# True when eval() is called because a deferrable device changed
		# (and not just because it's time to refresh): the evaluation can't be skipped.
		self.evalForced = True

	def getNodes(self):
		"""
		Return nodes concerned by a defined strategy
		"""
		return self.network.getNodesForStrategy(self.strategyId)

	def request(self, node, on:bool, reason:str=None, *, register:bool=None, persistent:bool=False):
		"""
		Ask the arbiter to switch on/off a node. The strategy never switches devices itself:
		 the arbiter decides at the end of the cycle (priority, power margin, constraints,
		 other strategies...).
		:param persistent: The arbiter retries each cycle until it is done
		 (Use it if you will not ask again, like at the end of a period).
		"""
		return self.network.arbiter.submit(node, on, self.strategyId, reason,
			register=register, persistent=persistent)

	def _switchSchedulableWitchIsOff(self, node, doSwitchOn):
		"""
		Like switchSchedulable() but for node off and switchable
		"""
		if doSwitchOn and node.isScheduled():
			accepted, why = self.network.arbiter.canSwitchOn(node)
			if not accepted:
				self.logger.info(why)
				return False
			self.logger.info("Ask to switch on '%s'.", node.id)
			return self.request(node, True, "Scheduled, power margin available", register=True)
		self.logger.debug("Node '%s' is off.", node.id)
		return False

	def switchSchedulable(self, node, doSwitchOn, persistent:bool=False):
		"""
		Ask to switch on or off a node, according to its schedule.
		param node: Node to switch on
		param doSwitchOn: Set if we want to switch on or off
		param persistent: Retry each cycle until it is switched off.
		return: True if node is on (or asked to be switched on)
		"""
		if node.isSwitchable():
			if node.isOn():
				isScheduled = node.isScheduled()
				if not isScheduled or not doSwitchOn:
					self.logger.info("Switch off '%s' due to %s.",
						node.id, "elapsed time" if not isScheduled else "strategy")
					self.request(node, False,
						"Scheduled time elapsed" if not isScheduled else "Strategy",
						register=False, persistent=persistent)
				else:
					self.logger.debug("Node %s isOn for %s more seconds", \
						node.id, node.getSchedule().duration)
					return True
			else:
				return self._switchSchedulableWitchIsOff(node, doSwitchOn)
		else:
			self.logger.debug("switchOn() : Node is not switchable : %s.", node.id)
		return False

	def switchOffAll(self):
		"""
		Switch of all connected devices with this strategy.
		"""
		self.logger.debug("EnergyStrategy.switchOffAll(%s)", self.strategyId)
		ok = True
		for elem in self.getNodes():
			# self.logger.debug("Switch off '%s'", elem.id)
			mytype = type(elem)
			if mytype is Switch:
				if elem.isSwitchable() and self.switchSchedulable(elem, False, persistent=True):
					self.logger.warning("Fail to switch off '%s'",elem.id)
					ok = False
			elif mytype is FeedbackSwitch:
				elem.setToMin()
		return ok

	def getPlannedPeriods(self, now):
		"""
		Periods when this strategy plans to have devices on (Displayed in the web timeline).
		Can be overload by strategies which know their futur.
		:return: list of (nodeId, start, end) with end>now
		"""
		del now
		return []

	def getSchedulableNodes(self):
		"""
		Return the list of nodes that should be scheduled by the user, using the HTTP UI
		 to start (or stop) the device
		"""
		return self.getNodes()

	def getDeferrable(self, node, durationInSecs:int):
		"""
		return: a Deferable device witch can be encapsulated if usefull
		This function can be overload.
		"""
		return DefaultDeferrable(node, durationInSecs)

	def updateDeferables(self):
		"""
		Update scheduled devices list.
		It evolved if a node as been manually added or removed
		 or scheduled duration have been manually changed.
		A duration which just decreases because the device is on is the normal countdown,
		 not a change.
		Return true if schedule has been updated
		"""
		# self.logger.debug("EnergyStrategy.updateDeferables()")
		update = False
		for node in self.getNodes():
			nodeId = node.id
			isScheduled = node.isScheduled()
			deferable = self.deferables.get(nodeId, None)
			if deferable is None:
				if isScheduled: # Add a new deferrable
					update = True
					self.deferables[nodeId] = self.getDeferrable(node, node.getSchedule().duration)
			else:
				if not isScheduled: # Remove a deferrable
					del self.deferables[nodeId]
					update = True
				else:
					oldDuration = deferable.getDuration()
					duration = node.getSchedule().duration
					if duration!=oldDuration: # update a deferrable
						deferable.setDuration(duration)
						if duration>oldDuration or not node.isOn():
							update = True
		self.logger.debug("EnergyStrategy.updateDeferables() => %s : %s", update, self.deferables)
		return update

	def check(self, now=None):
		"""
		Check and eval if necessary
		- EMHASS optimization
		- power margin
		- conformity to EMHASS plan
		"""
		# self.logger.debug("EnergyStrategy.check()")
		if now is None:
			now = datetime.datetime.now()
		changed = self.updateDeferables()
		if changed or self.nextEvalDate is None or now>self.nextEvalDate:
			# self.logger.debug("EnergyStrategy.check() : eval")
			self.evalForced = changed or self.nextEvalDate is None
			self.evalTime = now
			self.eval()
			# 'now' and not datetime.now() : the time can be simulated.
			self.nextEvalDate = now + self.evalFrequence

	def eval(self):
		"""
		This function must be overload
		"""
		self.logger.debug("EnergyStrategy.eval() must be overload")

	def apply(self, cycleDuration, now):
		"""
		This function must be overload
		"""
		del now
		self.logger.debug("EnergyStrategy.apply() must be overload")
		return cycleDuration

	def updateNetwork(self, cycleDuration, now=None):
		"""
		Generic function to updateNetwork base on algorythm
		In that case, sub-strategy must implement :
		- eval()
		- apply(cycleDuration, now)
		"""
		if now is None:
			now = datetime.datetime.now()
		self.check(now)
		return self.apply(cycleDuration, now=now)


	def switchOnMax(self):
		"""
		Switch on nodes, by priority, as long as they fit in the power margin.
		Each switch on reduces the margin available for the next ones.
		Return True if at least one is on, or if there is no margin at all.
		"""
		self.logger.info("%s.switchOnMax()", self.strategyId)
		marginPower = self.network.getMarginPowerOn()
		if marginPower<=0:
			self.logger.info("Can't switch on devices: not enough power margin : %s", marginPower)
			return True
		switchOn = False
		for elem in self.getNodes():
			mytype = type(elem)
			if mytype is Switch:
				switchOn = self.switchSchedulable(elem, True) or switchOn
			elif mytype is FeedbackSwitch:
				elem.setToMax()
		return switchOn

	def getVal(self, key:str):
		"""
		Function for eval in self.testCondition to get Home-Assistant entity value.
		"""
		# self.logger.debug("SwitchOffStrategy.getVal(%s)",key)
		val = self.network.networkUpdater.getValue(key)
		self.logger.debug("SwitchOffStrategy.getVal(%s) = %s", key, val)
		return val
