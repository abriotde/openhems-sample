"""
Main and Generic classes to manage contracts
"""
import logging
from openhems.modules.util import ConfigurationException, CastException
from .rte_contract import (
	RTETempoContract, RTEHeuresCreusesContract, RTETarifBleuContract
)
from .generic_contract import GenericContract
from .sobry_contract import SobryContract
from .frank_contract import FrankContract


# pylint: disable=too-few-public-methods
class Contract:
	"""
	Main super lass for contracts
	"""
	logger = logging.getLogger(__name__)

	@staticmethod
	def get_contract(contract_dict, generic_configuration, network_updater):
		"""
		Method to return a contract from YAML configuration dict
		"""
		classname = contract_dict.get("class", None)
		if classname is None:
			msg = "Missing mandatory 'class' atribute for contract."
			raise ConfigurationException(msg)
		try:
			classname = classname.lower()
			contract = None
			if classname.endswith("contract"):
				classname  = classname[:-8]
			if classname.startswith("rte"):
				if classname=="rtetempo":
					contract = RTETempoContract.fromdict(contract_dict, generic_configuration, network_updater)
				elif classname=="rteheurescreuses":
					contract = RTEHeuresCreusesContract.fromdict(contract_dict, generic_configuration)
				elif classname=="rtetarifbleu":
					contract = RTETarifBleuContract.fromdict(contract_dict, generic_configuration)
			elif classname in ("sobry", "sobrysoflex", "soflex"):
				contract = SobryContract.fromdict(contract_dict, generic_configuration)
			elif classname in ("frank", "frankenergie", "frankdynamique"):
				contract = FrankContract.fromdict(contract_dict, generic_configuration)
			elif classname=="generic":
				contract = GenericContract.fromdict(contract_dict, generic_configuration)
			# Contract.logger.info("Contract: %s", contract)
			return contract
		except CastException as e:
			raise ConfigurationException(e.message) from e

	def get_price(self, now=None):
		"""
		Return the electrycity cost. Should be overload	
		"""
		del now
		self.logger.warning("Function getElectricityCost() should be overload")
		return 1
