"""
Drivers of external sources of consumption data, specific to a country or a provider.
Configured by the 'driver' section : {class: france_linky, version: 2.0, conso_token, conso_prm}
"""
import logging
from .france_linky_api import FranceLinkyApi, FranceLinkyApiError

DRIVERS = {"france_linky": FranceLinkyApi}


def get_driver(configuration, *, days:int=7, logger=None):
	"""
	Create the driver of the 'driver' section of the configuration.
	:param ConfigurationManager configuration: the whole configuration
	:return: the driver, None if there is none, or it is not usable.
	"""
	logger = logger if logger is not None else logging.getLogger(__name__)
	classname = str(configuration.get("driver.class") or "").strip().lower()
	if not classname:
		return None
	driver_class = DRIVERS.get(classname)
	if driver_class is None:
		logger.error("Unknown driver class '%s' (known : %s)", classname, ", ".join(DRIVERS))
		return None
	version = configuration.get("driver.version")
	if not driver_class.is_supported_version(version):
		logger.error("Driver '%s' : unsupported version '%s' (supported : %s)",
			classname, version, ", ".join(driver_class.VERSIONS))
		return None
	driver = driver_class(configuration.get("driver.conso_token"),
		configuration.get("driver.conso_prm"), days=days, logger=logger)
	return driver if driver.is_configured() else None
