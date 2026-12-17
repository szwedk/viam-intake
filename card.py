"""Offline, printable Viam handoff card. Treat the result like a Wi-Fi password."""

from html import escape
from string import Template

import segno
from segno.helpers import make_wifi_data


def render(model: str, serial: str, ssid: str, password: str, *, sample: bool = False) -> str:
    """Return a single HTML document. The QR carries only the robot hotspot details."""
    wifi = make_wifi_data(ssid=ssid, password=password, security="WPA")
    qr = segno.make_qr(wifi, error="q", encoding="utf-8")
    # Stations verify existing cards byte for byte. Keep the original template
    # for devices issued before the switch to the Viam hotspot prefix.
    template = _VIAM_CARD if ssid.startswith("viam-setup-") else _CARD
    return template.substitute(
        model=escape(model),
        serial=escape(serial),
        ssid=escape(ssid),
        password=escape(password),
        qr=qr.svg_inline(omitsize=True, border=4, svgclass=None),
        sample='<strong class="sample">Sample only · Fictional setup details</strong>' if sample else "",
    )


_VIAM_CARD = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Connect your robot to Viam</title>
<style>
* { box-sizing: border-box }
body { margin: 0; color: #161616; background: #f5f5f5; font: 16px/1.45 "Helvetica Neue", Arial, sans-serif }
main { max-width: 44rem; margin: 2rem auto; padding: 2.5rem; background: white; overflow-wrap: anywhere }
header { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .5em; border-top: 4px solid; padding-top: .8em }
header, dd { font: bold .95em/1.5 Menlo, Consolas, monospace }
h1, h2, p, figure, dd { margin: 0 }
h1 { margin: .8em 0 .6em; font-size: clamp(1.8rem, 5vw, 2.4rem); line-height: 1.1; letter-spacing: -.04em }
h2 { font-size: 1.23em; line-height: 1.25; margin-bottom: .35em }
section { padding: 1.2em 0; border-top: 1px solid #ccc }
p + p { margin-top: .5em }
a { color: inherit; text-underline-offset: .16em }
.join { display: grid; grid-template-columns: minmax(0, 1fr) 11em; align-items: center; gap: 1em }
dl { margin: .8em 0 0 }
dt, footer { color: #444; font-size: .9em }
dd { user-select: all; white-space: pre-wrap }
dd + dt { margin-top: .45em }
figure { text-align: center; font-size: .9em }
svg { display: block; width: 100%; height: auto; background: white; shape-rendering: crispEdges }
footer { border-top: 2px solid #161616; padding-top: .9em }
.sample { color: #942900 }
@media screen and (max-width: 44rem) {
  main { margin: 0; padding: 1.25rem }
}
@media screen and (max-width: 36rem) {
  .join { grid-template-columns: 1fr }
  figure { width: min(100%, 13em); justify-self: center }
}
@page { margin: 14mm }
@media print {
  body { font-size: 11pt; background: white }
  main { margin: 0; padding: 0; max-width: none }
  section, footer { break-inside: avoid }
  .join { grid-template-columns: minmax(0, 1fr) 44mm }
}
</style>
</head>
<body>
<main>
<header><span>$model</span><span>Unit ID&nbsp; $serial</span></header>
$sample
<h1>Connect your robot to Viam</h1>
<section>
  <h2>1. Sign in to Viam</h2>
  <p>While online, open <a href="https://app.viam.com/">app.viam.com</a> on your phone.
  Sign in or create your own account. Choose your organization and location, then select
  <strong>Add machine</strong>. Name it and leave it empty.</p>
  <p>Open the status menu beside the machine name and copy <strong>Machine cloud credentials</strong>.</p>
</section>
<section class="join">
  <div>
    <h2>2. Join the robot’s hotspot</h2>
    <p>Power on the robot. After about two minutes, scan the QR code or join manually.
    Stay connected if you see “No internet.”</p>
    <dl><dt>Network</dt><dd>$ssid</dd><dt>Password</dt><dd>$password</dd></dl>
  </div>
  <figure><div role="img" aria-label="Wi-Fi code for the robot’s hotspot">$qr</div>
    <figcaption>Scan to join Wi-Fi</figcaption>
  </figure>
</section>
<section>
  <h2>3. Connect to your Wi-Fi</h2>
  <p>If <strong>Smart Machine Setup</strong> doesn’t open, visit <a href="http://viam.setup/">http://viam.setup/</a>
  or <a href="http://10.42.0.1/">http://10.42.0.1/</a>.</p>
  <p>Choose your home Wi-Fi and enter its password. Paste the credentials from step 1 into
  <strong>Device Config</strong> and tap <strong>Save</strong>.</p>
  <p>Rejoin your usual Wi-Fi. In a few minutes, look for <strong>Live</strong> in
  <a href="https://app.viam.com/fleet/machines">Viam Fleet</a>.</p>
</section>
<footer><strong>Keep this card private.</strong> Never enter your Viam account password in Device Config.</footer>
</main>
</body>
</html>
""")


_CARD = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Connect your robot to Viam | RoboStore</title>
<style>
* { box-sizing: border-box }
body { margin: 0; color: #15272a; background: #edf2f3; font: 16px/1.47 "Helvetica Neue", Arial, sans-serif }
main { max-width: 48rem; margin: 2rem auto; padding: 2rem 3rem; background: white; border-top: 7px solid #03c6d9 }
header, .device { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: .35rem 1.2rem }
.brand { font-size: 1.35em; letter-spacing: -.035em; font-weight: 800 }
.brand span, a, .number { color: #006d79 }
.sample { color: #8f3417; font-size: .92em }
h1, h2, p, figure, dl, dd { margin: 0 }
h1 { text-wrap: balance; font-size: clamp(2rem, 5vw, 2.65rem); line-height: 1.06; margin: .66em 0 .25em; letter-spacing: -.035em }
.device { margin-bottom: 1.5em; color: #3e5357; overflow-wrap: anywhere }
.device b { color: #15272a }
a { text-underline-offset: .15em; text-decoration-thickness: 1px; font-weight: 650 }
a:hover { color: #00353b; text-decoration-thickness: 2px }
a:focus-visible { outline: 2px solid #008797; outline-offset: .2em }
section { display: grid; grid-template-columns: 2em minmax(0,1fr); column-gap: 1em; padding: 1.25em 0; border-top: 1px solid #b6c8ca }
.number { font-size: 1.45em; font-weight: 700; line-height: 1.14; font-variant-numeric: tabular-nums }
h2 { font-size: 1.3em; letter-spacing: -.02em; line-height: 1.25; margin-bottom: .4em }
p + p, dl + p { margin-top: .6em }
.join { display: grid; grid-template-columns: minmax(0,1fr) 10.5em; gap: 1em; align-items: start }
dl { margin-top: .8em; display: grid; gap: .2em .9em; grid-template-columns: max-content minmax(0,1fr) }
dt { color: #3e5357 }
dd { font: bold 1em/1.5 Menlo, Consolas, monospace; overflow-wrap: anywhere; white-space: pre-wrap; user-select: all }
figure { align-self: center; text-align: center; color: #30484c; font-size: .93em; font-weight: 600 }
svg { display: block; width: 100%; height: auto; background: white; shape-rendering: crispEdges }
footer { color: #3e5357; font-size: .91em; border-top: 2px solid #15272a; padding-top: 1em }
footer strong { color: #15272a }
@media screen and (max-width: 48rem) {
  main { margin: 0; padding: 1.5em clamp(1.1em, 5vw, 2.5em) }
}
@media screen and (max-width: 38rem) {
  section { grid-template-columns: 1.4em minmax(0,1fr); column-gap: .65em }
  .number { font-size: 1.15em; line-height: 1.35 }
  .join { grid-template-columns: minmax(0,1fr); gap: .6em }
  figure { width: min(12em, 100%); justify-self: center }
  dl { grid-template-columns: minmax(0,1fr); gap: 0 }
  dt { margin-top: .35em; font-size: .9em }
}
@page { margin: 14mm }
@media print {
  body { font-size: 11pt; background: white }
  main { max-width: none; padding: 4mm 0 0; margin: 0; border-top-width: 4pt }
  h1 { font-size: 28pt }
  .device { margin-bottom: 1em }
  section { padding: 5mm 0; break-inside: avoid }
  .join { grid-template-columns: minmax(0,1fr) 43mm }
  figure, footer { break-inside: avoid }
}
</style>
</head>
<body>
<main>
<header><div class="brand">Robo<span>Store</span></div>$sample</header>
<h1>Connect your robot to Viam</h1>
<div class="device"><b>$model</b><span>Unit ID&nbsp; $serial</span></div>
<section>
  <span class="number" aria-hidden="true">01</span>
  <div>
    <h2>Start on your usual Wi-Fi</h2>
    <p>On your phone or laptop, open <a href="https://app.viam.com/">app.viam.com</a>.
    Sign in or create your own account. Choose your organization and location, then create a new machine.</p>
    <p>Open the part status menu beside the machine name and copy <strong>Machine cloud credentials</strong>.
    Keep them on this device for step 3.</p>
  </div>
</section>
<section>
  <span class="number" aria-hidden="true">02</span>
  <div class="join">
    <div>
      <h2>Join the robot’s hotspot</h2>
      <p>Power on your robot and allow about two minutes. Scan this code with your phone’s camera or use the details below in Wi-Fi settings.</p>
      <dl><dt>Network</dt><dd>$ssid</dd><dt>Password</dt><dd>$password</dd></dl>
      <p>Stay connected even if you see “No internet.”</p>
    </div>
    <figure><div role="img" aria-label="Wi-Fi code for the robot’s setup hotspot">$qr</div>
      <figcaption>Scan to join Wi-Fi</figcaption>
    </figure>
  </div>
</section>
<section>
  <span class="number" aria-hidden="true">03</span>
  <div>
    <h2>Finish on the setup page</h2>
    <p>If the page doesn’t open, visit <a href="http://viam.setup/">http://viam.setup/</a>.
    Choose your usual Wi-Fi and enter its password if prompted. Paste the credentials from step 1 into
    <strong>Device Config</strong> and select <strong>Save</strong>.</p>
    <p>Reconnect to your usual Wi-Fi. Give the robot a few minutes, then check
    <a href="https://app.viam.com/fleet/machines">Machines</a> in Viam for <strong>Live</strong>.</p>
  </div>
</section>
<footer>
  <p><strong>Need help?</strong> If the setup page won’t load, check the network name above and open
  <a href="http://10.42.0.1/">http://10.42.0.1/</a>. If the hotspot returns, rejoin it and check your Wi-Fi password.</p>
  <p><strong>Keep this card private.</strong> The code contains your hotspot password.
  Never send anyone your machine credentials or enter your Viam account password on the robot.</p>
</footer>
</main>
</body>
</html>
""")
