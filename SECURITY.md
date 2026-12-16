# Security policy

## Supported versions

Security fixes are made on the latest released version. Please update to the latest version of OpenHEMS (and of the [Home Assistant add-on](https://github.com/abriotde/openhems-addon)) before reporting a problem.

## Reporting a vulnerability

**Please don't open a public issue** for a security problem.

Report it privately, using one of these ways:

* the GitHub private report: **Security → Report a vulnerability** on <https://github.com/abriotde/openhems-sample/security/advisories/new>;
* or by email to **contact@openhomesystem.com**, with "OpenHEMS security" in the subject.

Please include what you found, how to reproduce it, the version, and the possible impact. We will answer as soon as possible, work with you on a fix, and credit you in the changelog if you wish.

## Good to know when you deploy OpenHEMS

OpenHEMS controls devices in your home, so please protect it like any other home automation service:

* **The web interface has no authentication.** Anyone who can reach it can schedule your devices and edit the configuration. Don't expose its port (8000 by default) to the Internet. Keep it on your local network, or put it behind a reverse proxy with authentication and HTTPS (examples are in the `reverse-proxy-https` folder), or behind a VPN.
* **Treat the configuration as code.** Conditions written in the configuration (for example a device `condition`) are evaluated by a restricted expression evaluator, which allows only comparisons and arithmetic, not arbitrary Python. Still, only people you trust should be able to edit it.
* **Protect your secrets.** The Home Assistant long-lived token is stored in the configuration (`api.long_lived_token`) or in `config/openhems.secret.yaml`. Never publish them (for instance in an issue or a log): remove tokens, passwords and API keys first. If a token was published by mistake, revoke it in Home Assistant right away.
* **Use a dedicated token** for OpenHEMS, so that you can revoke it without affecting anything else.
