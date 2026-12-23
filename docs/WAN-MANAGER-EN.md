# WAN Manager — dual WAN management

This MIT-licensed fork of [linux-dual-wan-failover](https://github.com/fidpa/linux-dual-wan-failover)
manages IPv4 default-route preference across two NetworkManager uplinks.
It does not replace Mihomo, Xray, Tailscale or their firewall rules.

## Setup
Use a systemd/NetworkManager Linux host, two separately addressed modem LANs
and an out-of-band management path. Verify actual interface/connection names
before editing configuration. Do not run competing route managers.

```bash
git clone -b feature/wan-manager https://github.com/Xenofan-git/WAN-Manager
cd WAN-Manager
sudo ./install.sh --with-web-ui
sudoedit /etc/linux-dual-wan-failover/failover.conf
```
Configure PRIMARY_IFACE/BACKUP_IFACE and the corresponding NetworkManager
connections, gateway, metrics, and FAILOVER_WEB_LABEL_PRIMARY/BACKUP.
Start core services only after validating the network, as explained in the
[quickstart](tutorial/01-quickstart.md).

The panel is loopback-only (127.0.0.1:8091). In non-interactive installations,
it remains locked until the owner sets an administrator:
```bash
sudo /usr/local/lib/linux-dual-wan-failover/web/venv/bin/python /usr/local/lib/linux-dual-wan-failover/web/src/web/set-admin.py
sudo systemctl enable --now failover-web
```
Configure a trusted HTTPS reverse proxy, LAN or Tailnet ACLs, and
FAILOVER_WEB_CSRF_HOSTS for the actual panel hostname. Do not expose HTTP
or the management panel publicly. HTMX is vendored; no CDN required.

## Operation
Automatic mode uses availability scoring and recovery gates. Manual mode
persists the selected preferred carrier across daemon restarts and ordinary
updates. If that link physically disappears, the OS may use the remaining
route; the dashboard distinguishes configured mode from the real kernel route.
Quota protection remains absolute. History differentiates unreadable DB from
no events. The metric collector measures independent latency/loss/DNS/HTTP;
actual LTE RSRP/RSRQ/SINR requires supported modem telemetry and hardware tests.
