# WAN Manager — управление двумя WAN

Форк [linux-dual-wan-failover](https://github.com/fidpa/linux-dual-wan-failover)
с сохранением лицензии MIT. Панель не заменяет Mihomo, Xray, Tailscale или
сетевой экран: переключает основной маршрут IPv4 между двумя интерфейсами
NetworkManager.

## Подготовка
- Linux с systemd и NetworkManager. ARM64 Debian 13 проверяется на изолированной VM.
- Два модема с разными LAN-подсетями, например 192.168.10.0/24 и 192.168.20.0/24.
- На NanoPi R5C: основной Beeline (TR-601) — eth0; резерв MTS (4GR) — eth1.
  Имена интерфейсов проверять через `ip -br link`, не применять вслепую.
- Wi-Fi и VPN оставляются в M-UI Fusion; убедиться, что его TProxy ограничен WLAN,
  а оба WAN независимы от перехвата. Не включать монитор поверх другого
  менеджера маршрутов.

Установка и настройка на **отдельной** системе:
```bash
git clone -b feature/wan-manager https://github.com/Xenofan-git/WAN-Manager
cd WAN-Manager
sudo ./install.sh --with-web-ui
sudoedit /etc/linux-dual-wan-failover/failover.conf
```
Настройте `PRIMARY_IFACE`, `BACKUP_IFACE`, имена соединений NetworkManager,
gateway/метрики (см. пример конфигурации и исходное руководство),
`FAILOVER_WEB_LABEL_PRIMARY="Beeline"`, `FAILOVER_WEB_LABEL_BACKUP="MTS"`.
После проверки кабелей и независимого доступа запускайте службы по
[инструкции](tutorial/01-quickstart.md).

Панель по умолчанию слушает только 127.0.0.1:8091. Установщик предлагает
задать администратора интерактивно; для неинтерактивной установки панель
закрыта до явной настройки:
```bash
sudo /usr/local/lib/linux-dual-wan-failover/web/venv/bin/python /usr/local/lib/linux-dual-wan-failover/web/src/web/set-admin.py
sudo systemctl enable --now failover-web
```
Не открывайте HTTP-порт в Интернет. Для доступа с телефона и компьютера
используйте HTTPS reverse proxy с доверенным сертификатом и LAN/Tailnet
ACL (пример в systemd/failover-web.nginx.example); настройте разрешённый
hostname в FAILOVER_WEB_CSRF_HOSTS. Пароль не задаётся по умолчанию.
HTMX уже включён в исходники и не зависит от CDN.

## Режимы
- Automatic: оценка доступности, переход на резерв, обратный переход после
  стабильности. Интервалы и гистерезис выбираются под реальные сети.
- Manual: предпочтительный оператор сохраняется между перезапусками и
  обычными обновлениями в /var/lib/linux-dual-wan-failover/selection-mode.
  Пока выбранный WAN не доступен, ОС может оставить доступный маршрут;
  панель отдельно показывает фактический маршрут и желаемый режим. Это не
  режим принудительного отключения другого WAN. Ограничение квоты действует
  в любом режиме.
- Журнал сообщает о фактических подтверждённых переключениях. Недоступность
  истории обозначается отдельно, а не как пустой список.

Показатели задержки, потерь, DNS и HTTP измеряются независимо от VPN.
RSRP/RSRQ/SINR и статус SIM конкретных модемов требуют отдельного
поддерживаемого интерфейса Tandem и практической проверки.
