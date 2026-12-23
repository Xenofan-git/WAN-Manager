# WAN Manager — ARM64 acceptance, 2026-12-23

Upstream v0.17.2: `513be8f2dfe608749a534c5cffe7b1bc2199c4af`.
Runtime candidate: `b22de36b21806a156da81894597460294fdbfa38`.
Subsequent documentation, deterministic test fixture and formatting changes
do not change the tested routing logic.

Stand: Debian 13 ARM64 KVM, isolated two simulated WAN uplinks with one physical
upstream, two vCPU and 1 GiB RAM. Real HTTP(S) and UDP DNS from a separate guest
network namespace through the real Mihomo TProxy listener; no production
traffic, secrets, or public management endpoints.

| Scenario | Outcome |
|---|---|
| Web Python suite on cloud and Debian ARM64 | PASS 169/169 |
| Bash suite on ARM64 | PASS 237 / SKIP 10 / FAIL 0 |
| Update installer from upstream, root umask 077 | PASS |
| Root password setup, unavailable before configuration | PASS HTTP 503 |
| Anonymous request; configured administrator | PASS HTTP 401 / 200 |
| Vendor JS served locally, SHA-256 verified | PASS |
| Mode request requires CSRF and rejects quota-blocked backup | PASS automated |
| Authenticated Web API select backup; kernel and state agree | PASS 16.2 s |
| Backup remains selected beyond shortened automatic failback gates | PASS 55 s hold |
| Manual backup survives orchestrator restart | PASS 3.4 s |
| Manual primary selection | PASS 12.9 s |
| Return to automatic mode | PASS 6.6 s |
| NetworkManager primary connection disconnected while carrier stays up | PASS 16.2 s |
| Primary reconnects, automatic return | PASS 22.5 s |
| HTTPS 200 and actual UDP DNS before and after route switches | PASS |
| Existing TProxy route rule, table, ingress scope unchanged | PASS |
| SQLite history visible; old 6 records preserved and total rises to 10 | PASS |
| Read-only query as unprivileged Web-UI user; write denied | PASS |
| Ruff and Bash syntax checks | PASS |
| Real two independent LTE operators, signal strength, SIM/APN and modem API | NOT TESTED |
| Guest OS reboot with manual selection; physical cable removal | NOT TESTED |
| Browser visual layout via Chromium | NOT TESTED: browser executable unavailable in test runner |
| Production R5C installation, real VPN and LTE recovery | NOT TESTED |

Timing is end-to-end from API request or interface change to the expected
state observed by a poll; settings were deliberately shortened on the lab
stand. Production timings depend on link quality, selected monitoring gates
and hardware. Manual mode persists desired preference, not a firewall lock
on the other uplink; an absent route may cause the kernel to use another
available WAN. No paid resources, production modifications or release tag.
