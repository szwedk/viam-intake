# RoboStore Intake

## Platform
Web. A local receiving station runs in a colleague's browser, including when launched by the Mac app.

## Stack
Python and the existing HTML customer-card workflow. Local static assets, JavaScript and CSS keep the release usable without cloud dependencies at the bench.

## Users
Receiving technicians need equal access to guided installation on a fresh G1 EDU and authenticated SSH intake on approved computers. Their colleagues install the same public GitHub release independently.

## Product purpose
Preinstall Viam on supported development computers, leave ownership to the customer and produce the correct private setup card. Keep physical identification, access verification, installation, network checks and customer claim distinct.

## Constraints
Never scan a network for targets, move a robot, submit customer credentials, expose a support key or report a software probe as a completed installation. Keep customer data on the receiving station. Reuse the RoboStore identity and the private handoff card's terminology.
