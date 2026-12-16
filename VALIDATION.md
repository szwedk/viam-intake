# Viam intake validation · 1.2.0

## Physical G1-D pilot

**Viam confirmed Live over the existing network.** The approved pilot used an AArch64 Jetson Orin NX development PC2 on Ubuntu 20.04.6. Viam showed Agent **1.3.1** and Server **1.20.0**. Internet, DNS, peer-to-peer and LAN checks passed. No hardware blocks were configured. This test covered software delivery and connectivity only.

| Step | Evidence |
|---|---|
| Identity | The hub matched the Jetson hardware identity over Ethernet and Wi-Fi and displayed one computer. **Run intake check** succeeded. Both links remained available during intake. |
| Prior installation | The original agent matched the official SHA-256 and repeatedly restarted without a machine configuration. After verifying the original service, the operator applied the [legacy guard](legacy_pc2.py). A second run returned `already-guarded`. The enabled service waited inactive for credentials with Viam network and system configuration flags removed. |
| Prepare for customer | A temporary, private operator profile sent the intake report and setup guide to the physical PC2. The received content hashes matched. Manual selection and **Send to robot** verified the same files again without creating duplicates. The existing agent stayed in place. |
| Separate pilot activation | On the authorized pilot only, the [local claim helper](claim_local.py) installed matching Viam machine credentials outside the dashboard. The root-owned file had mode `0600`, the systemd service became active and Viam confirmed **Live**. No Viam machine credentials passed through the receiving hub. |

### Native hotspot limitations

The pilot’s NetworkManager 1.22.10 falls below the [Viam Agent 1.3.1 provisioning minimum of 1.30](https://github.com/viamrobotics/agent/blob/v1.3.1/subsystems/networking/networking_linux.go#L151-L161). Unitree Upgrade already uses TCP 80, which the native setup portal needs. The installed Python 3.8.10 supports the local claim helper. The native hotspot installer requires Python 3.10 or newer. Leave the vendor services in place.

A separate, time-limited test of an isolated NetworkManager 1.42.4 on the same G1-D detected the Wi-Fi radio. Changing the radio mode interrupted access. This experiment is outside the release. A single radio cannot provide concurrent Wi-Fi client and AP service on this driver. Do not use this approach for production intake.

This pilot used the [existing-network route](G1.md#customer-setup-without-a-hotspot). Fresh agent-only staging, direct IPv4 cable pairing, native hotspot provisioning, a phone joining the hotspot, and cold-boot recovery still need separate physical G1 qualification. No motion commands were issued. Keep identifiers, credentials, cards and logs private.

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
- Mac launchd registered the per-user queue, completed multiple runs with an empty inbox and returned exit 0. The H2 Plus transfer used DWService. Automatic SSH staging of a fresh physical arrival remains to be exercised.

## Software checks

The automated suite covers isolated operator accounts, session expiry, private file permissions, approvals, SSH host-key checking, queue retries, offline setup, board and adapter filtering, guard behavior, rollback, card rendering and read-only MCP. Fixture checks also cover agent-only staging, paired-device recognition, rechecking hardware after installation, skipped or failed transfers, hidden credential input and refusal to overwrite a claim. Run the commands in the [build instructions](README.md#rebuild-and-verify) for the exact release. Tests use temporary stations and mocked or isolated targets. Hardware evidence is limited to the pilots described above. No physical AgiBot was tested.

A browser check on an isolated local station exercised registration, saved SSH defaults, USB download, profile editing, sign-out, login, refresh and quit. The sample customer handout fit on one A4 or US Letter page when rendered digitally. A QR reader decoded the fictional Wi-Fi payload. A physical print remains untested.

The physical H2 pilot preceded the public dashboard and subsequent guard hardening. It validates that pilot’s Wi-Fi and local portal behavior. It does not establish end-to-end success for the released software on a new robot. Raw logs, device identifiers, credentials and cards stay off the public repository.
