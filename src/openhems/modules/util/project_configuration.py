"""
Usefull to get informations from this project : 
version, name, maintainers from pyproject.toml (or metadata if installed)
"""

from pathlib import Path
from importlib.metadata import version, metadata, PackageNotFoundError
import toml # pylint: disable=E0401

ROOT_DIR = Path(__file__).parents[2]
# In your openhems/__init__.py



# or read other metadata:
class ProjectConfiguration:
	"""
	Usefull to get informations from this project
	  : version, name, maintainers from pyproject.toml 
	Use metadata only if installed.
	"""

	def __init__(self, open_hems_project_conf_path=None):
		# In your openhems/__init__.py
		try:
			self._mode = 1
			self._version = version("openhems")
			self._conf = metadata("openhems")
		except PackageNotFoundError:
			# case we run project as standalone
			# No metadata will be found
			self._mode = 0
			conf = self.get_conf_from_pyproject(open_hems_project_conf_path)
			project = conf.get("project", {})
			self._version = project.get("version",0.3)
			self._conf = project

	def get_conf_from_pyproject(self, open_hems_project_conf_path):
		"""
		Get the project configuration from pyproject.toml file instead of metadata (When not installed)
		"""
		open_hems_project_conf_path = Path(__file__)
		for path in Path(__file__).parents:
			open_hems_project_conf_path = path / "pyproject.toml"
			if open_hems_project_conf_path.is_file():
				break
		else:
			return {}
		with open_hems_project_conf_path.open('r', encoding="utf-8") as file:
			return toml.loads(file.read())

	def get_version(self):
		"""
		Return current project version.
		"""
		return self._version

	def get_maintainers(self):
		"""
		Return current project maintainers.
		"""
		print("Project configuration:", self._conf)
		if self._mode==1:
			return self._conf.get('Maintainer', 'Unknown')
		return self._conf['maintainers']

	def get_urls(self):
		"""
		get projects urls
		"""
		if self._mode==1:
			url_entries = self._conf.get_all('Project-URL')
			all_urls = {}
			for entry in url_entries:
				label, url = entry.split(", ", 1)
				all_urls[label] = url
			return all_urls
		return self._conf['urls']

	def get_conf(self):
		"""
		get all configurations
		"""
		return self._conf

	def get_licence(self):
		"""
		Get Licence
		"""
		return "GPL-3.0-or-later"

	def get_contact(self):
		"""
		Get contact information
		"""
		if self._mode==1:
			return self._conf.get('Maintainer-email', 'Unknown')
		return self._conf['maintainers'][0]['email']

	def get_name(self):
		"""
		Get project name
		"""
		if self._mode==1:
			return self._conf['Name']
		return self._conf['name']
