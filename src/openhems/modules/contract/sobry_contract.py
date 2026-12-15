"""
Module to manage Sobry contracts (SoFlex offer).
The SoFlex price follows the EPEX Spot (France day-ahead) market:
 price(kWh) = EPEX_spot(kWh) * coefficient + supplement
The EPEX Spot forecasts are read with EpexSpotApi.
"""
from .epex_spot_api import EpexSpotApi # pylint: disable=unused-import
from .flexible_contract import FlexibleContract


class SobryContract(FlexibleContract):
	"""
	Sobry SoFlex contract: price indexed on the EPEX Spot market.
	Off-peak periods are managed by FlexibleContract.
	:param float coefficient: multiplier applied on EPEX Spot price in EUR/kWh
	:param float supplement: fixed price in EUR/kWh added (Sobry margin, TURPE, taxes...)
	:param str zone: bidding zone of the EPEX Spot market
	:param api: EPEX Spot prices provider (default: EpexSpotApi(zone))
	"""
	def __init__(self, *, coefficient=1.0, supplement=0.0, zone="FR", api=None, **kwargs):
		super().__init__(**kwargs)
		self.coefficient = coefficient
		self.supplement = supplement
		self.api = api if api is not None else EpexSpotApi(zone, self.logger)

	def __str__(self):
		return (f"SobryContract(coefficient={self.coefficient}, supplement={self.supplement}, "
			f"defaultPrice={self.default_price}, sellPrice={self.sell_price}, "
			f"offpeakHours={self.offpeak_hours}, maxOffpeakPrice={self.max_offpeak_price})")

	@staticmethod
	def fromdict(dict_conf, configuration):
		"""
		Parse a configuration dict to create a SobryContract
		"""
		keys = (dict_conf, configuration, "sobry")
		return SobryContract(
			coefficient=FlexibleContract.get("coefficient", keys, "float"),
			supplement=FlexibleContract.get("supplement", keys, "float"),
			zone=FlexibleContract.get("zone", keys, "str"),
			**FlexibleContract.extract_flexible_from_dict(dict_conf, configuration, "sobry")
		)

	def _to_price(self, spot):
		return spot * self.coefficient + self.supplement

	def get_slots(self, day, now=None):
		"""
		Return: EPEX Spot slots of the day, with price of the contract (EUR/kWh).
		"""
		return [(start, self._to_price(spot)) for start, spot in self.api.get_day(day, now)]
