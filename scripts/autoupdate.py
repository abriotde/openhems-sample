#!/usr/bin/env python3
"""
Script to update OpenHEMS installation automatically.
"""

import os
import sys
from pathlib import Path
import re
import time
import functools
import importlib
from zipfile import ZipFile
import git # https://gitpython.readthedocs.io/en/stable/tutorial.html#submodule-handling
import requests
import toml # pylint: disable=E0401
from packaging.version import Version
PATH_ROOT = Path(__file__).parents[1]
sys.path.append(str(PATH_ROOT)+"/src")
#pylint: disable=wrong-import-position, import-error
from openhems.modules.util.project_configuration import ProjectConfiguration

postupdateScriptRegexp = re.compile('postupdate-(?P<version>[0-9.]*)\\.py')
gitCommitIdRegexp = re.compile('^[a-z0-9A-Z]{40}$')

def cmp_versions(a, b):
	"""
	Function to compare versions numbers (like 1.0.3 and 1.3.0)
	"""
	va = Version(a)
	vb = Version(b)
	if va<vb:
		return -1
	if va>vb:
		return 1
	return 0

class Updater:
	"""
	Updater to update OpenHEMS installation automatically
	"""
	@staticmethod
	def init_from_env():
		"""
		Init Python variables from OS environment (instead of CLI arguments).
		"""
		path = os.environ.get('OPENHEMS_PATH')
		user = os.environ.get('OPENHEMS_USER', 'root')
		branch = os.environ.get('OPENHEMS_BRANCH', 'main')
		tmp_dir = Path(os.environ.get('tmpDir', '/tmp'))
		project_name = "openhems-sample"
		myupdater = Updater(project_name, path, tmp_dir=tmp_dir, user=user, branch=branch)
		# myupdater.addSubmodule("emhass", "lib/emhass", maintainer="davidusb-geek")
		return myupdater

	def __init__(self, project_name, path, *, tmp_dir:Path="/tmp", user="root", branch="main",
			maintainer='abriotde', subprojects=None):
		"""
		If len(branch)>20 we consider it as gitcommit id
		"""
		self.project_name = project_name
		self.path = path
		if not tmp_dir.exists():
			os.mkdir(tmp_dir)
		self.tmp_dir = tmp_dir / "autoupdate"
		if not self.tmp_dir.exists():
			os.mkdir(self.tmp_dir)
		os.chdir(self.tmp_dir)
		self.user = user
		self.branch = branch
		self.maintainer = maintainer
		self.subprojects = subprojects
		self.git_host = "github"

	def get_raw_url(self, path):
		"""
		Return url to get raw file.
		"""
		url = ""
		if self.git_host=="github":
			url="https://raw.githubusercontent.com/" \
				+ self.maintainer+"/"+self.project_name+"/"+self.branch+"/"+path
		else:
			print("ERROR : unknown git host : ", self.git_host
				,". Only 'github' is supported.")
			sys.exit(1)
		return url

	def update_from_git_clone(self):
		"""
		Git clone in order to get sources.
		"""
		tmp_repo = self.tmp_dir / self.project_name
		if not tmp_repo.is_dir():
			url = self.get_git_url()
			print("INFO : Clone ",url," on ",self.tmp_dir)
			git.Repo.clone_from(url, tmp_repo)
			repo = git.Repo(tmp_repo)
		else:
			repo = git.Repo(tmp_repo)
			print("INFO : Update git repository ",repo.remotes.origin.url," on ",tmp_repo)
			repo.remotes.origin.pull()
		repo.refs.main.checkout()
		for submodule in repo.submodules:
			sdir = tmp_repo / submodule.path
			if not sdir.is_dir():
				sdir.mkdir()
			print("INFO Update ",repr(submodule))
			submodule.update(init=True, force=True)
			submodule.module().heads.master.checkout(force=True)
		self.copy_on_prod_except(tmp_repo)


	def add_submodule(self, project_name, relativ_path, *, tmp_dir=None, user="root",
			branch="main", maintainer=None, subprojects=None):
		"""
		Add a git submodule.
		"""
		# TODO : find in git submodules and path and branches
		if maintainer is None:
			maintainer = self.maintainer
		if tmp_dir is None:
			tmp_dir = self.tmp_dir / project_name
		path = self.path + "/" + relativ_path
		submodule = Updater(project_name, path, tmp_dir=tmp_dir, user=user, branch=branch
			, maintainer=maintainer, subprojects=subprojects)
		if self.subprojects is None:
			self.subprojects = []
		self.subprojects.append(submodule)

	def get_git_url(self):
		"""
		Return url for git clone of wall project.
		"""
		if self.git_host=="github":
			return "https://github.com/"+self.maintainer+"/"+self.project_name+".git"
		return ""

	def get_zip_url(self):
		"""
		Return url to get git sources as zip.
		"""
		is_git_commit_id = gitCommitIdRegexp.match(self.branch)
		if self.git_host=="github":
			suburl = self.branch if is_git_commit_id else ("refs/heads/"+self.branch)
			url = "https://codeload.github.com/"\
				+self.maintainer+"/"+self.project_name+"/zip/"+suburl
		else:
			print("ERROR : unknown git host : ", self.git_host
				,". Only 'github' is supported.")
			sys.exit(1)
		return url

	def postupdate(self, starting_version, current_version):
		"""
		Run specific script to updates things between 2 versions.
		"""
		# print("postupdate(",startingVersion,", ",currentVersion,")")
		if starting_version==current_version:
			return False
		postupdate_path = self.path+"/scripts/postupdate/"
		versions = []
		if not os.path.exists(postupdate_path):
			return True
		for f in os.listdir(postupdate_path):
			match = postupdateScriptRegexp.match(f)
			if os.path.isfile(postupdate_path+"/"+f) and match:
				versions.append(match["version"])
			else:
				print("Skip:",f)
		cmp_items_py3 = functools.cmp_to_key(cmp_versions)
		versions.sort(key=cmp_items_py3)
		inside = False
		for version in versions:
			if not inside:
				if cmp_versions(starting_version, version)<0:
					inside=True
			else:
				if cmp_versions(version, current_version)>0:
					return True
			if inside:
				print("> Run postupdate ",version)
				mod_name = "postupdate-"+version
				filepath = self.path+"/scripts/postupdate/"
				# https://betterstack.com/community/questions/how-to-import-python-module-dynamically/
				spec = importlib.util.spec_from_file_location(mod_name, filepath)
				module = importlib.util.module_from_spec(spec)
				spec.loader.exec_module(module)
				module.update()
		return True

	def update_from_extract(self):
		"""
		Download and extract new version
		"""
		zipfile = self.tmp_dir / (self.project_name+"-"+self.branch+".zip")
		if os.path.exists(zipfile):
			os.remove(zipfile)
		url = self.get_zip_url()
		print("Download ", url)
		res = requests.get(url, timeout=30)
		with zipfile.open('wb') as fd:
			fd.write(res.content)
			with ZipFile(zipfile, 'r') as zf:
				print("Extract ", zipfile)
				zf.extractall(self.tmp_dir)
				zf.close()
				return self.copy_on_prod_from_file_list(
					self.tmp_dir / (self.project_name+"-"+self.branch)
				)
		return False

	def copy_on_prod_from_file_list(self, tmp_path):
		"""
		Copy on prod a limited filelist.
		"""
		print("Copy on prod ", tmp_path, " => ", self.path)
		path =  tmp_path / 'scripts/files.lst'
		with path.open('r', encoding="utf-8") as exe_list:
			for file in exe_list.readlines():
				filepath = tmp_path / (file.strip())
				if filepath.is_file():
					print("chmod 755 ", filepath)
					filepath.chmod(0o755)
				else:
					print("ERROR : chmod 755 ", filepath)
		for subdir in ["src","scripts", "docs", "tests", "pyproject.toml"]:
			spath = tmp_path / subdir
			print(" - ",str(spath))
			if spath.is_dir():
				ok = os.system('rsync -apzh "'+str(spath)+'" "'+str(self.path)+'/"')
			else:
				ok = os.system('rsync -pzh "'+str(spath)+'" "'+str(self.path)+'/"')
			if ok!=0:
				print("ERROR : OpenHEMS/Update : Fail copy directory '"+subdir+"'")
				return False
		if self.subprojects is not None:
			self.subprojects.update()
		return True

	def copy_on_prod_dir_except(self, tmp_path, relativ_path=None):
		"""
		Copy on prod folder directory except some know files (.git)
		"""
		print("Copy on prod repository ",tmp_path," / ",relativ_path)
		if relativ_path is None:
			relativ_path = Path('.')
		origin = tmp_path / relativ_path
		destination = self.path / relativ_path
		if not destination.is_dir():
			os.mkdir(destination)
		for file in os.listdir(origin):
			if file not in ['.', '..', 'config']  and not file.find('.git'):
				src = origin / file
				if src.is_dir():
					self.copy_on_prod_dir_except(tmp_path, relativ_path / file)
				else:
					self.copy_on_prod_file(tmp_path, relativ_path / file)

	def copy_on_prod_file(self, tmp_path, relativ_path):
		"""
		Copy on prod a single file
		"""
		print("Copy on prod file ",tmp_path," / ",relativ_path)
		os.rename(tmp_path / relativ_path, self.path / relativ_path)

	def copy_on_prod_except(self, tmp_path):
		"""
		Copy on prod a directory
		"""
		self.copy_on_prod_dir_except(tmp_path)
		return True

	def get_current_version(self):
		"""
		Return instaled version number
		"""
		conf = ProjectConfiguration()
		return conf.get_version()

	def get_latest_version(self):
		"""
		Return last version number available for install
		"""
		version_url	= self.get_raw_url('/pyproject.toml')
		res = requests.get(version_url, timeout=30)
		# print(res," for ",versionUrl)
		if res.status_code!=200:
			return None
		pyproject = toml.loads(res.content.decode("utf-8"))
		return pyproject.get("project", {}).get("version")

	def check4update(self):
		"""
		Check if new versions are availables.
		"""
		print("Check for new version")
		latest_version = self.get_latest_version()
		starting_version = self.get_current_version()
		print('Your OpenHEMS version is "'+starting_version+'"')
		if latest_version is None or starting_version is None:
			print('Fail. Try later.')
			return False
		if starting_version!=latest_version:
			print('New version available ("'+latest_version+'"). Updating...')
			ok = self.update_from_extract()
			if not ok:
				print("ERROR : OpenHEMS/Update : Fail")
				return False
			current_version = self.get_current_version()
			self.postupdate(starting_version, current_version)
			self.restart_open_hems_server()
			print("Successfully update. Your OpenHEMS version was ",
				starting_version," and is now ", current_version)
			return True
		print("No new version available. Nothing more to do.")
		return True

	def restart_open_hems_server(self):
		"""
		Restart OpenHEMS server.
		"""
		os.system('systemctl stop openhems.service')
		time.sleep(3)
		os.system('systemctl start openhems.service')

updater = Updater.init_from_env()
updater.check4update()
# print("Latest version : "+updater.getLatestVersion())
# print("Current version : "+updater.getCurrentVersion())
