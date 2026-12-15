"""
Module to manage Frank Énergie "Contrat dynamique" (France).
The price of each kWh follows the EPEX Spot (France day-ahead) market, slot by slot:
 price(kWh) = (EPEX_spot(kWh) + supplyFee + supplement) * (1 + vat)
 - supplyFee: Frank Énergie supply cost (0.019 EUR/kWh excluding taxes)
 - supplement: other costs excluding taxes: TURPE (grid) variable part and excise duty
 - vat: VAT rate
There is no price ceiling: a negative EPEX Spot price can give a negative price,
 and such slots are naturally the cheapest ones (off-peak).
No public API gives Frank Énergie prices in France, they are computed from EPEX Spot ones.
"""
from .epex_spot_api import EpexSpotApi
from .flexible_contract import FlexibleContract


class FrankContract(FlexibleContract):
	"""
	Frank Énergie "Contrat dynamique": price indexed on the EPEX Spot market.
	Off-peak periods are managed by FlexibleContract.
	:param float supplyFee: supply fee in EUR/kWh excluding taxes
	:param float supplement: other fees in EUR/kWh excluding VAT (TURPE, excise duty...)
	:param float vat: VAT rate (0.2 for 20%)
	:param str zone: bidding zone of the EPEX Spot market
	:param api: EPEX Spot prices provider (default: EpexSpotApi(zone))
	"""
	def __init__(self, *, supply_fee=0.019, supplement=0.07, vat=0.2, zone="FR", api=None,
	             **kwargs):
		super().__init__(**kwargs)
		self.supply_fee = supply_fee
		self.supplement = supplement
		self.vat = vat
		self.api = api if api is not None else EpexSpotApi(zone, self.logger)

	def __str__(self):
		return (f"FrankContract(supplyFee={self.supply_fee}, supplement={self.supplement}, "
			f"vat={self.vat}, defaultPrice={self.default_price}, sellPrice={self.sell_price}, "
			f"offpeakHours={self.offpeak_hours}, maxOffpeakPrice={self.max_offpeak_price})")

	@staticmethod
	def fromdict(dict_conf, configuration):
		"""
		Parse a configuration dict to create a FrankContract
		"""
		keys = (dict_conf, configuration, "frank")
		return FrankContract(
			supply_fee=FlexibleContract.get("supplyFee", keys, "float"),
			supplement=FlexibleContract.get("supplement", keys, "float"),
			vat=FlexibleContract.get("vat", keys, "float"),
			zone=FlexibleContract.get("zone", keys, "str"),
			**FlexibleContract.extract_flexible_from_dict(dict_conf, configuration, "frank")
		)

	def _to_price(self, spot):
		return (spot + self.supply_fee + self.supplement) * (1 + self.vat)

	def get_slots(self, day, now=None):
		"""
		Return: EPEX Spot slots of the day, with price of the contract (EUR/kWh, VAT included).
		"""
		return [(start, self._to_price(spot)) for start, spot in self.api.get_day(day, now)]
