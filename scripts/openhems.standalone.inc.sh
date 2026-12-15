
function installOpenHemsPrerequisites {
	echo "Install OpenHEMS server"
	sudo apt install -y python3-pandas python3-yaml python3-astral python3-virtualenv python3-toml python3-importlib-metadata python3.11-venv
	cd $OPENHEMS_PATH
	python3 -m venv .venv --system-site-packages
	source .venv/bin/activate
	pip install streamlit scikit-opt streamlit-monaco-yaml
}

function installOpenHems {
	echo "Install OpenHEMS"
}

function installOpenHemsService {
cat >openhems.service <<EOF
[Unit]
Description = OpenHEMS server (core and web).
After = docker.target

[Service]
# User=openhems
Environment="PYTHONPATH=$OPENHEMS_PATH/src"
ExecStart=$OPENHEMS_PATH/.venv/bin/python3 -m openhems
StandardOutput=append:$OPENHEMS_LOGPATH/openhems.service.log
StandardError=append:$OPENHEMS_LOGPATH/openhems.service.error.log
SyslogIdentifier=OpenHEMS
Restart=always

[Install]
WantedBy = multi-user.target
EOF
	activate_service openhems.service
}

function updateOpenHEMS {
	cd $OPENHEMS_PATH/scripts
	mkdir -p $TMP_DIR/openhems-sample
	TMP_DIR=$TMP_DIR/openhems-sample
	export OPENHEMS_PATH
	export OPENHEMS_USER
	export OPENHEMS_BRANCH
	export TMP_DIR
	$OPENHEMS_PATH/scripts/autoupdate.py
}

function startOpenHEMS {
	cd $OPENHEMS_PATH
	mkdir -p $OPENHEMS_LOGPATH
	export PYTHONPATH=$OPENHEMS_PATH/src
	cmd="$OPENHEMS_PATH/.venv/bin/python3 -m openhems --conf $OPENHEMS_PATH/config/openhems.yaml --logfile $OPENHEMS_LOGPATH/openhems.log"
	echo "Start OpenHEMS server : $ $cmd"
	$cmd
}

# TODO : Install custom Python + venv ?
# https://wiki.crowncloud.net/index.php?How_to_Install_Python_3_11_on_Debian_11 (3.11.10)
# virtualenv --python="/usr/bin/python2.6" "/path/to/new/virtualenv/"
# https://www.tderflinger.com/using-systemd-to-start-a-python-application-with-virtualenv

# Venv
# sudo apt install libffi-dev
