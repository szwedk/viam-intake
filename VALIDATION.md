# Viam intake validation

## Physical G1-D pilot

The hub verified the same Jetson over Ethernet link-local and Wi-Fi and displayed a single connected computer. A live **Run intake check** succeeded in a temporary operator session. No movement, controller calls, power cycling or network changes were requested.

The original unclaimed Viam service reached 691 restarts. After verifying the vendor binary and unit, the operator applied the reversible [service guard](legacy_pc2.py) to wait for a nonempty customer configuration and omit the optional networking and system configuration flags. A second run returned `already-guarded`. The stock unit remained enabled and inactive. NetworkManager and Unitree Upgrade were active, with both connections intact. No Viam machine was claimed.

**Hold for native hotspot setup.** An Ethernet link-local check matched the Jetson hardware serial hash on the AArch64 Orin NX development PC2. Wi-Fi was active. This check did not exercise the dashboard’s direct IPv4 cable workflow.

| Observed on Ubuntu 20.04.6 | Effect |
|---|---|
| A user-installed Viam Agent v1.3.1 matched the official SHA-256. The service restarted repeatedly with no machine configuration. | The binary was present. Customer enrollment and **Live** status remain unverified. |
| NetworkManager 1.22.10 | [Viam Agent v1.3.1 requires 1.30 or newer](https://github.com/viamrobotics/agent/blob/v1.3.1/subsystems/networking/networking_linux.go#L151-L161) for provisioning. |
| Python 3.8.10 | The intake installer requires Python 3.10 or newer. |
| Unitree Upgrade owned TCP 80 | The Viam setup portal needs that port. Preserve the vendor service. |

No machine was claimed and no motion commands were issued. The pilot does not establish a repair, customer registration or working hotspot. See the [existing-network alternative](G1.md#customer-setup-without-a-hotspot). Keep raw serials, credentials and logs private.

## Physical H2 Plus pilot · December 16, 2026

The authorized H2 Plus development computer reported Intel Core i7-1355U, Ubuntu 22.04.4, NetworkManager 1.36.6. It reported one connected, AP-capable Wi-Fi interface. Both internal Ethernet interfaces were up before and after the test. DWService provided an existing administrative session. No new support agent, SSH key, Viam account, control module or motion command was added. No reboot was issued.

| Check | Result |
|---|---|
| Identity and prior state | The PC2 public host key read over DWService matched its Wi-Fi address. Probe reported no previous Viam installation. |
| Staging | The verified online installer downloaded the pinned Viam Agent v1.3.1 x86-64 binary directly on PC2. A repeat invocation returned **already-staged** with identical SSID. |
| Secret handling | Defaults and card were root-owned mode 0600. The downloaded private card matched the on-device SHA-256 and the local QR renderer byte for byte. The unit label is derived from the PC2 machine ID. It is not a manufacturer serial. |
| Timed live test | With the robot left stationary, an independent recovery timer was armed before launching the installed binary as a transient service with the same networking arguments. The normal warehouse guard remained installed. The test process had an 85-second runtime limit. |
| Real radio and portal | At 11:52:41 a.m. ET the selected hardware adapter reported AP mode, the expected unique SSID, WPA-PSK and 10.42.0.1/24. A local HTTP request on PC2 with the viam.setup host header found RoboStore and Device Config. DNS, DHCP, HTTP and provisioning listeners were present. |
| Recovery | Viam logged hotspot shutdown. The original Wi-Fi profile reconnected. The Mac confirmed the same PC2 SSH host key and DWService reconnected. The saved AP profile had autoconnect off. All staging hashes matched. |
| Final state | The installed service is enabled and inactive. The factory-profile condition returned 1, which skips startup while this unclaimed unit uses its warehouse connection. No machine credentials or viam-server were present. The current Wi-Fi and original support access remain in place for this pilot. |

The Mac redacted Wi-Fi names during the scan. The live check established AP mode and portal service on the H2. It did not establish independent over-the-air association from a physical phone. No customer was enrolled. Cold boot, physical client DHCP/DNS, cloud registration, viam-server startup, **Live** status, vendor networking under operation and motion safety remain outside this test. Before any shipment, retire the pilot’s warehouse access and finish the [shipment checklist](HANDOFF.md#before-any-shipment).

## Isolated Linux checks

ARM64 lab results were collected using a disposable Ubuntu 24.04 VM, v1.3.1, NetworkManager 1.46, virtual Wi-Fi radios and isolated network namespaces.

- The actual offline archive staged a simulated H2 Plus companion twice with the same credentials. A separate virtual client joined the protected AP, obtained DHCP, resolved viam.setup and loaded the portal.
- A second simulated G2 companion passed the station's SSH host pin, probe, approval and receipt sequence on a loopback-only test target. Card copies matched and used mode 0600. The systemd condition kept the simulated warehouse Wi-Fi connected. After a separate start away from it, the client joined the new AP and reached the portal.
- No guest cloud credentials were provided. The simulated G2 was a Linux companion, with no physical AgiBot involved.
- A temporary offline image tree was prepared with the real offline package and its service link was verified. The supplier image has not been booted on hardware.
- Mac launchd registered the per-user queue, completed multiple runs with an empty inbox and returned exit 0. The pilot's actual transfer used DWService. Live SSH enrollment of a new arrival on this Mac remains to be exercised.

## Software checks

The automated suite covers isolated operator accounts, session expiry, private file permissions, approvals, SSH host-key checking, queue retries, offline setup, board and adapter filtering, guard behavior, rollback, card rendering and read-only MCP. Run the commands in the [build instructions](README.md#rebuild-and-verify) for the exact release. Tests use temporary stations and mocked or isolated targets. They do not qualify a physical G1 or AgiBot.

A browser check on an isolated local station exercised registration, saved SSH defaults, USB download, profile editing, sign-out, login, refresh and quit. The sample customer handout fit on one A4 or US Letter page when rendered digitally. A QR reader decoded the fictional Wi-Fi payload. A physical print remains untested.

The physical H2 pilot preceded the public dashboard and subsequent guard hardening. It validates that pilot’s Wi-Fi and local portal behavior. It does not establish end-to-end success for the released software on a new robot. Raw logs, device identifiers, credentials and cards stay off the public repository.
