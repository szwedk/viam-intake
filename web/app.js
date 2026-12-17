'use strict';
const byId = id => document.getElementById(id);
const show = (id, visible = true) => { byId(id).hidden = !visible; };
const put = (id, value) => { byId(id).textContent = value; };
const errorAt = (id, message = '') => {
  put(id, message); show(id, !!message);
  if (message && ['importNotice','importError','queueError'].includes(id)) show('activity');
};
const auth = byId('authForm'), ssh = byId('sshForm'), approve = byId('approveForm');
const prepareForm = byId('prepareModels'), prepareButton = byId('prepareAction');
const modelInput = byId('robotModel'), otherInput = byId('otherModel');
const computer = byId('computerRole'), address = byId('ethernetHost');
const brandRadios = [...byId('brandSwitch').querySelectorAll('input')];
const selectedBrand = () => brandRadios.find(radio => radio.checked).value;
let options = null;
const field = (form, name) => form.elements.namedItem(name);
const values = form => Object.fromEntries(new FormData(form));
let mode, profile, check, polling, busy = false, requestId = 0;
let pendingImport = null, queuedRefresh = false, returnToCable = false, pairedDevice = '';
let deviceTimer, deviceRequest = null, scanRequest = null, lastDevices = '', devicesChanged = false;
let token = sessionStorage.getItem('intake') || '';
let bootstrap = location.hash.slice(1) || sessionStorage.getItem('setup') || '';
history.replaceState(null, '', location.pathname);

async function api(action, fields = {}, signal) {
  const session = action === 'register' ? bootstrap : token;
  let response;
  try {
    response = await fetch('/api/' + action, {
      method:'POST', headers:{'Content-Type':'application/json', 'X-Intake-Session':session},
      body:JSON.stringify(fields), signal
    });
  } catch {
    throw new Error('Station unavailable. Reopen RoboStore Intake on this computer.');
  }
  const data = await response.json();
  if (response.status === 403 && session && session === token) {
    clearSession();
    authView('login');
    errorAt('authError', 'Your session ended. Sign in again.');
  }
  if (!response.ok) throw new Error(data.error || 'Check your details and try again.');
  return data;
}

function clearSession() {
  clearInterval(polling);
  stopDevices();
  token = bootstrap = '';
  profile = check = options = null;
  brandRadios[0].checked = true;
  prepareForm.reset();
  resetModels();
  show('activity', false);
  returnToCable = false;
  pairedDevice = '';
  pendingImport = null;
  byId('manifestFile').value = '';
  for (const id of ['moreOptions','autoSteps']) byId(id).open = false;
  for (const id of ['empty','queueHint','importNotice']) show(id, false);
  sessionStorage.removeItem('intake');
  sessionStorage.removeItem('setup');
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  for (const f of [auth, ssh, approve]) f.reset();
  for (const id of ['stationName','machine','rows','profileOpen','queueState','watchDetail','importList','importNotice']) put(id, '');
  field(approve, 'interface').replaceChildren();
  for (const id of ['sshError','queueError','importError','cableError']) errorAt(id);
}

function authView(next) {
  mode = next;
  const edit = mode === 'profile', login = mode === 'login';
  show('loading', false); show('home', false); show('auth');
  show('profileOpen', false); show('logout', edit); show('quit', edit);
  show('operator', !login); show('defaults', !login); show('passwordLabel', !edit);
  show('passwordHint', mode === 'register'); show('cancelEdit', edit);
  byId('defaults').open = edit;
  auth.reset();
  for (const key of ['name','station','key','user']) field(auth,key).disabled = login;
  field(auth,'password').disabled = edit;
  field(auth,'password').autocomplete = login ? 'current-password' : 'new-password';
  if (edit) for (const [key, value] of Object.entries(profile)) field(auth,key).value = value;
  put('authTitle', edit ? 'Operator profile' : login ? 'Sign in to Intake' : 'Set up your station');
  put('authIntro', edit ? 'SSH settings stay on this computer.' : login ? '' : 'Create a local operator account.');
  show('authIntro', !login);
  put('authAction', edit ? 'Save profile' : login ? 'Sign in' : 'Create profile');
  put('passwordText', login ? 'Local password' : 'Create a local password');
  const needsLink = mode === 'register' && !bootstrap;
  errorAt('authError', needsLink ? 'Open the app’s setup link to begin. On this computer, open ~/.robostore-viam/setup.html or launch the app again.' : '');
  byId('authAction').disabled = needsLink;
  document.title = byId('authTitle').textContent + ' · RoboStore';
}

function dashboard(user) {
  profile = user;
  clearPreparation();
  if (!options) loadOptions();
  updatePrepareButtons();
  auth.reset(); show('auth', false); show('loading', false);
  for (const id of ['home','profileOpen','logout','quit']) show(id);
  put('stationName', profile.station);
  put('profileOpen', profile.name);
  byId('profileOpen').title = 'Edit operator profile';
  document.title = 'Intake hub · RoboStore';
  clearInterval(deviceTimer);
  refreshDevices();
  deviceTimer = setInterval(refreshDevices, 15000);
  clearInterval(polling);
  refresh();
  polling = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
}

auth.addEventListener('submit', async event => {
  event.preventDefault();
  errorAt('authError');
  byId('authAction').disabled = true;
  try {
    const result = await api(mode, values(auth));
    if (result.token) {
      token = result.token;
      sessionStorage.setItem('intake', token);
      sessionStorage.removeItem('setup');
      bootstrap = '';
    }
    dashboard(result.profile);
    if (returnToCable) {
      returnToCable = false;
      openCable();
    }
  } catch (err) { errorAt('authError', err.message); }
  finally { field(auth,'password').value = ''; byId('authAction').disabled = false; }
});
byId('profileOpen').onclick = () => authView('profile');
byId('cancelEdit').onclick = () => { returnToCable = false; dashboard(profile); };
byId('logout').onclick = async () => {
  stopDevices();
  try { await api('logout'); }
  catch (err) { if (token) { clearSession(); authView('login'); errorAt('authError', err.message); } return; }
  clearSession(); authView('login');
};
byId('quit').onclick = async () => {
  try {
    await api('quit');
    clearSession();
    for (const id of ['home','auth','profileOpen','logout','quit']) show(id, false);
    put('loading','Station closed. You can close this tab.'); show('loading');
  } catch (err) { errorAt(byId('home').hidden ? 'authError' : 'queueError', err.message); }
};

function node(tag, title) {
  const element = document.createElement(tag);
  element.textContent = title;
  return element;
}
function stopDevices() {
  clearInterval(deviceTimer);
  if (deviceRequest) deviceRequest.abort();
  deviceRequest = scanRequest = null;
  devicesChanged = false;
  lastDevices = '';
  softwareState.clear();
  put('deviceList', '');
  put('deviceScan', '');
  show('deviceEmpty', false);
  for (const id of ['deviceError','deviceActionError','deviceNote','deviceNotice']) errorAt(id);
  clearPreparation();
  preparing();
  setDeviceBusy(false);
  prepareButton.disabled = true;
}
const softwareState = new Map();
function setDeviceBusy(pending) {
  updatePrepareButtons();
  byId('refreshDevices').disabled = pending;
  byId('deviceList').setAttribute('aria-busy', String(pending));
  for (const button of byId('deviceList').querySelectorAll('button')) {
    button.disabled = pending || button.dataset.locked === 'true';
  }
}

function needsSSH() { return !(profile?.user && profile?.key); }
function updatePrepareButtons() {
  const locked = !token || deviceRequest !== scanRequest || byId('cableOpen').disabled;
  prepareButton.disabled = locked || !options;
  put('prepareLabel', needsSSH() ? 'Set up SSH' : 'Prepare robot');
  const controls = [...brandRadios,modelInput,computer,address,otherInput];
  for (const control of controls) control.disabled = locked || !options;
  computer.disabled ||= !modelInput.value;
  otherInput.disabled ||= modelInput.value !== 'other';
}
function resetModels() {
  const choices = (options?.models || []).filter(item => item.brand === selectedBrand());
  modelInput.replaceChildren(new Option('Select model', ''), ...choices.map(item => new Option(item.model,item.model)));
  if (choices.length) modelInput.add(new Option('Other model…','other'));
  modelInput.value = '';
  chooseModel();
}
function chooseModel() {
  const brand = selectedBrand(), other = modelInput.value === 'other';
  const preset = options?.models.find(row => row.brand === brand && row.model === modelInput.value);
  const roles = other ? [brand.toLowerCase() + '-companion'] : preset?.profiles || [];
  const label = role => role.endsWith('-companion') ? 'Linux companion' :
    role === 'h2-plus-pc2' || ['G1-D','G1 EDU'].includes(preset?.model) ? 'Development PC2' : 'Development PC';
  computer.replaceChildren(...roles.map(role => new Option(label(role), role)));
  if (!roles.length) computer.add(new Option('Select model first', ''));
  otherInput.value = '';
  show('otherLabel', other);
  chooseComputer();
  if (other && !otherInput.disabled) otherInput.focus();
}
function chooseComputer() {
  clearPreparation();
  const g1 = computer.value === 'unitree-dev' && ['G1 EDU','G1-D'].includes(modelInput.value);
  address.value = g1 ? options.g1_host : '';
  address.placeholder = computer.value.endsWith('-companion') ? 'Companion IP' : 'Computer IP';
  put('setupRequirements', computer.value.endsWith('-companion')
    ? 'Use a separate Linux computer. Wi-Fi may pause during the hotspot test.'
    : 'Park the robot and use its approved development PC. Wi-Fi may pause during testing.');
  updatePrepareButtons();
}
async function loadOptions() {
  const session = token;
  try {
    const result = await api('intake-options');
    if (session !== token) return;
    if (!Array.isArray(result.models) || !result.models.length) throw new Error('Model list unavailable.');
    options = result;
    resetModels();
  } catch (err) {
    if (session === token) errorAt('prepareError', err.message + ' Reload to retry.');
  }
}
for (const radio of brandRadios) radio.onchange = resetModels;
modelInput.onchange = chooseModel;
computer.onchange = chooseComputer;
address.oninput = clearPreparation;
otherInput.oninput = () => { address.value = ''; clearPreparation(); };
prepareForm.onsubmit = event => event.preventDefault();
function clearPreparation() {
  errorAt('prepareError');
  byId('prepareResult').replaceChildren();
  show('prepareResult', false);
}
function preparing(model = '') {
  const pending = !!model;
  for (const id of ['cableOpen','profileOpen','quit','sshOpen']) byId(id).disabled = pending;
  byId('moreOptions').inert = pending;
  byId('prepareModels').setAttribute('aria-busy', String(pending));
  put('prepareStatus', pending ? 'Preparing ' + model + ' · Keep Ethernet connected.' : '');
  show('prepareProgress', pending);
}
prepareButton.onclick = async () => {
  if (!token || deviceRequest !== scanRequest || prepareButton.disabled || byId('home').hidden) return;
  if (needsSSH()) {
    authView('profile');
    field(auth, profile.user ? 'key' : 'user').focus();
    return;
  }
  if (!prepareForm.reportValidity()) return;
  const model = (modelInput.value === 'other' ? otherInput.value : modelInput.value).trim();
  const payload = {model, profile:computer.value, host:address.value.trim()};
  // Only a read-only discovery request may be interrupted. The installer verifies PC2 afresh.
  if (scanRequest) scanRequest.abort();
  scanRequest = null;
  const session = token;
  const request = deviceRequest = new AbortController();
  clearPreparation();
  preparing(model);
  setDeviceBusy(true);
  put('deviceScan', '');
  errorAt('deviceActionError'); errorAt('deviceNotice');
  try {
    const result = await api('prepare-customer', payload, request.signal);
    if (session !== token || request !== deviceRequest) return;
    if (result?.status !== 'customer-ready') throw new Error(result?.message || 'Check the PC2 and Ethernet connection.');
    if (result.model !== model || result.unclaimed !== true || result.hotspot_test !== 'passed' ||
        result.next_boot !== 'armed' || typeof result.id !== 'string' || !/^[a-f0-9]{12}$/i.test(result.id) ||
        typeof result.serial !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(result.serial)) {
      throw new Error('The station could not verify this handoff. Check the robot before shipping.');
    }
    const detail = node('div',''), title = node('strong', model + ' · ' + result.serial);
    title.prepend(icon('check'));
    detail.append(title, node('p','Hotspot tested. Unclaimed and ready for next boot.'));
    const card = node('button','Download private card');
    card.className = 'secondary';
    card.prepend(icon('guide'));
    card.onclick = () => {
      if (session === token && card.isConnected) downloadCard(result.serial, card);
    };
    byId('prepareResult').replaceChildren(detail,card);
    show('prepareResult');
  } catch (err) {
    if (session === token && request === deviceRequest) errorAt('prepareError', model + ' · ' + err.message);
  } finally {
    if (request === deviceRequest) {
      deviceRequest = null;
      preparing();
      setDeviceBusy(false);
      lastDevices = '';
      refreshDevices();
      refresh();
    }
  }
};

function icon(kind) {
  const paths = {
    agent:'M6 5h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM9 2v3m6-3v3m-6 14v3m6-3v3M1 9h3m-3 6h3m16-6h3m-3 6h3M9 9h6v6H9z',
    hotspot:'M2 8a16 16 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0M9 16a5 5 0 0 1 6 0M12 20h.01',
    guide:'M12 6q-5-3-10-1v14q5-2 10 1 5-3 10-1V5q-5-2-10 1Zm0 0v14',
    report:'M9 5H5v16h14V5h-4M9 3h6v4H9zM8 12l2 2 5-4m-7 7h8',
    tool:'M12 2 3 7v10l9 5 9-5V7L12 2Zm0 20V12l9-5M3 7l9 5m-5-7 9 5',
    lock:'M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5zM12 14v3',
    check:'M5 12l5 5L20 7',
    send:'m3 10 18-7-7 18-3-8-8-3Zm8 3L21 3',
    inspect:'M20 12a8 8 0 1 1-8-8M8 11l4 4L22 5'
  };
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg'), path = document.createElementNS(ns, 'path');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  path.setAttribute('d', paths[kind] || paths.tool);
  svg.append(path);
  return svg;
}

// Produce a dependency-first plan. Missing, blocked or circular requirements are unavailable.
function softwarePlan(items, id, path = new Set(), ordered = new Set()) {
  if (ordered.has(id)) return ordered;
  const item = items.get(id);
  if (!item || item.enabled !== true || path.has(id)) return null;
  path.add(id);
  for (const required of item.requires || []) {
    if (!softwarePlan(items, required, path, ordered)) return null;
  }
  path.delete(id);
  return ordered.add(id);
}

function readOnlyInfo(device) {
  if (device.configured !== true) return node('p', 'No changes are available for this computer.');
  const info = node('p', '');
  const dashboard = node('a', 'Open Viam Fleet ↗');
  dashboard.className = 'viamDashboard';
  dashboard.href = 'https://app.viam.com/';
  dashboard.target = '_blank';
  dashboard.rel = 'noopener noreferrer';
  info.append(dashboard);
  return info;
}

// Only the station can match a handoff receipt with a fresh probe of this PC.
// Pairing, an installed binary or a successful manual send are insufficient.
function customerHandoff(device, state) {
  const customer = device.customer || {};
  const ready = device.configured === false && customer.enabled === false && customer.status === 'customer-ready' &&
    customer.hotspot_test === 'passed' && typeof customer.serial === 'string' && !!customer.serial;
  const eligible = device.configured === false && customer.enabled === true &&
    customer.status === 'pending' && ['Ethernet', 'Ethernet + Wi-Fi'].includes(device.transport);
  const section = node('div',''), row = node('div',''), preview = node('div','');
  section.className = 'customerHandoff';
  row.className = 'prepareBar';
  const title = node('strong', ready ? 'Hotspot tested · Unclaimed' :
    eligible ? 'Viam Agent + hotspot' : 'Setup on hold');
  title.setAttribute('role','status');
  const action = node('button', ready ? 'Download card' : 'Prepare robot');
  action.className = 'prepareCustomer primary';
  action.prepend(icon(ready ? 'guide' : 'send'));
  action.dataset.locked = String(!eligible && !ready);
  action.disabled = !eligible && !ready;
  preview.append(title);
  if (ready || eligible) {
    preview.append(node('p', ready ? customer.serial + ' · Starts on next boot' :
      'Keep Ethernet connected. Wi-Fi may pause.'));
  } else {
    title.className = 'hotspotWarning';
    preview.append(node('p', (customer.status === 'blocked' && customer.detail) ||
      'Connect by Ethernet and refresh to check eligibility. A staged hotspot still needs a test.'));
  }
  row.append(preview);
  if (ready || eligible) row.append(action);
  section.append(row);
  if (ready) {
    action.onclick = () => downloadCard(customer.serial);
  } else if (eligible) {
    action.onclick = async () => {
      if (!token || deviceRequest || !action.isConnected || action.disabled || softwareState.get(device.id) !== state) return;
      const request = deviceRequest = new AbortController();
      clearPreparation();
      setDeviceBusy(true);
      errorAt('deviceNotice'); errorAt('deviceActionError');
      title.textContent = 'Customer handoff in progress';
      action.textContent = 'Preparing…';
      put('deviceScan', 'Preparing ' + device.label + ' · Keep Ethernet connected until checks finish.');
      try {
        const result = await api('send', {id:device.id, nodes:['customer-handoff']}, request.signal);
        if (request !== deviceRequest) return;
        if (result.status !== 'customer-ready' || result.hotspot_test !== 'passed' || !result.serial ||
            !Array.isArray(result.results) || result.results.length !== 1 ||
            result.results[0]?.id !== 'customer-handoff' || result.results[0].status !== 'verified') {
          throw new Error('Handoff was not verified. Check the robot before retrying.');
        }
        title.textContent = 'Hotspot test passed · Checking final state';
      } catch (err) {
        // A Wi-Fi change can replace the card or make it disappear on the next probe.
        if (request === deviceRequest) {
          errorAt('deviceActionError', device.label + ' · ID ' + device.id.toUpperCase() + ' · ' + err.message);
        }
      } finally {
        if (request === deviceRequest) {
          deviceRequest = null;
          state.chosen.clear();
          state.result = null;
          lastDevices = '';
          refreshDevices();
          refresh();
        }
      }
    };
  }
  return section;
}

function softwarePanel(device, card) {
  const catalog = device.nodes.map(item => device.configured === true && item.enabled
    ? {...item,enabled:false,status:'Locked',detail:'Customer configuration is present.'} : item);
  const items = new Map(catalog.map(item => [item.id, item]));
  const scope = JSON.stringify([device.id,device.label,device.model,device.host,device.interface,device.transport]);
  const eligibility = JSON.stringify(catalog.map(item => [item.id,item.label,item.enabled,item.status,item.requires]));
  let state = softwareState.get(device.id);
  if (!state || state.scope !== scope) {
    state = {scope, eligibility, chosen:new Set(), result:null};
    softwareState.set(device.id, state);
  } else if (state.eligibility !== eligibility) {
    state.chosen.clear();
    state.eligibility = eligibility;
  }
  const grid = node('div',''), bar = node('div',''), counter = node('span','');
  const send = node('button','Send to robot'), feedback = node('div','');
  grid.className = 'softwareGrid';
  grid.setAttribute('role','group');
  grid.setAttribute('aria-label','Software for ' + device.label);
  bar.className = 'sendBar';
  counter.setAttribute('role','status');
  send.className = 'sendSoftware secondary';
  send.prepend(icon('send'));
  feedback.className = 'sendResult';
  feedback.setAttribute('role','status');
  const tiles = new Map(), plans = new Map();
  function redraw() {
    for (const [id, tile] of tiles) tile.setAttribute('aria-pressed', String(state.chosen.has(id)));
    counter.textContent = state.chosen.size + ' selected';
    send.dataset.locked = String(!state.chosen.size);
    send.disabled = !!deviceRequest || !state.chosen.size;
    feedback.replaceChildren();
    feedback.hidden = !state.result;
    if (!state.result) return;
    (state.automatic ? prepareBar : bar).after(feedback);
    const summary = node('strong', state.result.message);
    if (state.result.error || state.result.results?.some(r => /fail|error|blocked|reject|skip/i.test(r.status)))
      summary.className = 'deliveryError';
    feedback.append(summary);
    for (const result of state.result.results || []) {
      const title = items.get(result.id)?.label || result.id;
      const line = node('p', [title, result.status, result.message].filter(Boolean).join(' · '));
      if (/fail|error|blocked|reject|skip/i.test(result.status)) line.className = 'deliveryError';
      feedback.append(line);
    }
  }
  for (const item of catalog) {
    const tile = node('button',''), top = node('span',''), mark = node('span','');
    const plan = softwarePlan(items, item.id);
    plans.set(item.id,plan);
    tile.className = 'softwareTile';
    tile.dataset.node = item.id;
    tile.dataset.locked = String(!plan);
    tile.disabled = !plan;
    top.className = 'tileTop';
    mark.className = 'tileCheck';
    mark.append(icon(plan ? 'check' : 'lock'));
    top.append(icon(item.id),mark);
    tile.append(top, node('strong',item.label),node('span',item.status));
    const requirements = (item.requires || []).map(id => items.get(id)?.label || id);
    let detail = item.detail || '';
    if (!plan && item.enabled) detail = 'A required component is unavailable.';
    else if (plan && requirements.length) detail = 'Includes ' + requirements.join(', ') + '. ' + detail;
    if (detail) tile.append(node('small', detail.trim()));
    tile.onclick = () => {
      if (deviceRequest || !plan || softwareState.get(device.id) !== state) return;
      if (state.chosen.has(item.id)) {
        for (const id of state.chosen) if (plans.get(id)?.has(item.id)) state.chosen.delete(id);
      } else for (const id of plan) state.chosen.add(id);
      state.result = null;
      redraw();
    };
    tiles.set(item.id,tile);
    grid.append(tile);
  }
  // Keep this list independent of manual choices, including locally approved add-ons.
  const standard = ['agent','hotspot','report','guide'];
  const preparation = new Set();
  for (const id of standard) {
    const plan = plans.get(id);
    if (plan && [...plan].every(key => standard.includes(key))) {
      for (const key of plan) preparation.add(key);
    }
  }
  const readOnly = ![...plans.values()].some(Boolean);
  const prepareBar = node('div',''), preview = node('div','');
  const prepare = node('button', 'Send standard set');
  prepare.className = 'sendStandard secondary';
  prepare.prepend(icon('send'));
  prepare.dataset.locked = String(!preparation.size);
  prepare.disabled = !preparation.size;
  prepareBar.className = 'prepareBar';
  if (readOnly) {
    preview.append(node('strong', 'Read only'), readOnlyInfo(device));
  } else {
    const labels = {agent:'Viam Agent', hotspot:'Viam hotspot', report:'the intake report', guide:'the setup guide'};
    const list = new Intl.ListFormat('en').format([...preparation].map(id => labels[id]));
    preview.append(node('strong', list ? 'Sends ' + list + '.' : 'No standard steps are available.'));
    const note = node('p','');
    if (!preparation.has('hotspot')) {
      const staged = items.get('hotspot')?.status === 'Staged';
      const hotspot = node('span', staged ? 'Hotspot staged. Verify before shipping. ' : 'Hotspot unavailable. ');
      if (!staged) hotspot.className = 'hotspotWarning';
      note.append(hotspot);
    }
    note.append('This sends files without running the customer hotspot test.');
    preview.append(note);
  }
  prepareBar.append(preview,prepare);
  prepare.onclick = () => deliver(prepare, [...preparation]);
  send.onclick = () => deliver(send, [...state.chosen]);
  async function deliver(trigger, nodes) {
    if (!token || deviceRequest || !nodes.length || !trigger.isConnected || trigger.disabled ||
        softwareState.get(device.id) !== state) return;
    const request = deviceRequest = new AbortController();
    clearPreparation();
    const label = trigger.textContent;
    state.automatic = trigger === prepare;
    setDeviceBusy(true);
    state.result = null;
    redraw();
    put('deviceScan', 'Sending to ' + (device.label || device.host) + '…');
    trigger.textContent = trigger === prepare ? 'Preparing…' : 'Sending…';
    try {
      const result = await api('send', {id:device.id, nodes}, request.signal);
      if (request !== deviceRequest) return;
      if (!result.message || !Array.isArray(result.results)) throw new Error('No delivery details returned. Check the robot before retrying.');
      state.result = result;
    } catch (err) {
      if (request === deviceRequest) state.result = {error:true,message:err.message};
    } finally {
      if (request === deviceRequest) {
        state.chosen.clear();
        deviceRequest = null;
        trigger.textContent = label;
        trigger.prepend(icon('send'));
        redraw();
        setDeviceBusy(false);
        put('deviceScan', '');
        refreshDevices();
        refresh();
      }
    }
  }
  bar.append(counter,send);
  bar.hidden = readOnly;
  if (device.configured === false) {
    const manual = node('details','');
    manual.className = 'manualTools';
    manual.open = !!state.expanded;
    manual.ontoggle = () => { if (manual.isConnected) state.expanded = manual.open; };
    manual.append(node('summary','Software & tools'),prepareBar,grid,bar,feedback);
    card.append(customerHandoff(device,state),manual);
  } else card.append(prepareBar,grid,bar,feedback);
  prepare.hidden = readOnly;
  redraw();
}

function deviceCard(device) {
  const card = node('article', ''), info = node('div',''), heading = node('div','');
  const verified = device.verified === true;
  card.className = verified ? 'device' : 'device unverified';
  card.tabIndex = -1;
  card.setAttribute('aria-label', device.label || device.model || device.host);
  info.className = 'deviceInfo';
  heading.className = 'deviceIdentity';
  const identity = node('span', verified ? 'Identity verified' : 'Needs verification');
  identity.className = 'deviceVerification';
  heading.append(node('h2', device.label || device.model || device.host), identity);
  const connection = node('p', [device.transport, device.host, device.interface,
    verified && device.id ? 'ID ' + device.id.toUpperCase() : ''].filter(Boolean).join(' · '));
  connection.className = 'deviceConnection';
  info.append(heading, connection);
  const detail = verified && device.configured === true ? 'Linked · Read only' :
    verified && device.customer ? '' :
    device.detail || (!verified ? 'Verify the computer’s identity before installing.' : '');
  if (detail) {
    const status = node('p', detail);
    status.className = 'deviceDetail';
    info.append(status);
  }
  const header = node('div','');
  header.className = 'robotHeader';
  header.append(info);
  const check = device.actions?.find(action => action.id === 'check');
  if (check) {
    const button = node('button', 'Check');
    button.className = 'intakeCheck quiet';
    button.prepend(icon('inspect'));
    button.onclick = () => runDeviceAction(device, check);
    header.append(button);
  }
  card.append(header);
  if (verified && device.configured === true) card.append(readOnlyInfo(device));
  else if (verified && device.nodes?.length) softwarePanel(device,card);
  else {
    softwareState.delete(device.id);
    if (verified) card.append(node('strong','Read only'), readOnlyInfo(device));
  }
  return card;
}
async function refreshDevices() {
  if (!token || byId('home').hidden || document.hidden || deviceRequest) return;
  const request = deviceRequest = scanRequest = new AbortController();
  setDeviceBusy(true);
  devicesChanged = false;
  if (!lastDevices) put('deviceScan', 'Checking connections…');
  try {
    const result = await api('devices', {}, request.signal);
    if (request !== deviceRequest) return;
    if (!Array.isArray(result.devices)) throw new Error('Could not read connected robots. Refresh to try again.');
    const snapshot = JSON.stringify(result.devices);
    if (snapshot !== lastDevices) {
      const current = new Set(result.devices.map(device => device.id));
      for (const id of softwareState.keys()) if (!current.has(id)) softwareState.delete(id);
      byId('deviceList').replaceChildren(...result.devices.map(deviceCard));
      lastDevices = snapshot;
    }
    if (pairedDevice && !devicesChanged && !document.querySelector('dialog[open]')) {
      const index = result.devices.findIndex(d => d.id === pairedDevice && d.verified === true);
      pairedDevice = '';
      if (index >= 0) {
        // Focus the card, never an installation button.
        const paired = byId('deviceList').children[index];
        paired.focus({preventScroll:true});
        paired.scrollIntoView({block:'nearest'});
      }
    }
    show('deviceEmpty', result.devices.length === 0);
    errorAt('deviceNote', result.devices.length ? result.note || '' : '');
    errorAt('deviceError');
    put('deviceScan', '');
  } catch (err) {
    if (request !== deviceRequest) return;
    lastDevices = '';
    softwareState.clear();
    put('deviceList','');
    show('deviceEmpty', false);
    errorAt('deviceNote');
    put('deviceScan', 'Device check unavailable');
    errorAt('deviceError', err.message);
  } finally {
    if (request === deviceRequest) {
      deviceRequest = scanRequest = null;
      setDeviceBusy(false);
      if (devicesChanged) refreshDevices();
    }
  }
}
async function runDeviceAction(device, action) {
  if (!token || deviceRequest) return;
  const request = deviceRequest = new AbortController();
  setDeviceBusy(true);
  errorAt('deviceNotice'); errorAt('deviceActionError');
  put('deviceScan', (device.label || device.host) + ' · ' + action.label + ' in progress…');
  let completed = false;
  try {
    const result = await api('device', {id:device.id, action:action.id}, request.signal);
    if (request !== deviceRequest) return;
    if (!result.message) throw new Error('No result returned. Refresh before trying again.');
    errorAt('deviceNotice', result.message);
    completed = true;
  } catch (err) {
    if (request !== deviceRequest) return;
    errorAt('deviceActionError', err.message);
  } finally {
    if (request === deviceRequest) {
      deviceRequest = null;
      setDeviceBusy(false);
      put('deviceScan', '');
      if (completed || devicesChanged) refreshDevices();
      if (completed) refresh();
    }
  }
}
byId('refreshDevices').onclick = refreshDevices;

async function downloadCard(serial, trigger) {
  const session = token;
  if (trigger) {
    if (trigger.disabled) return;
    trigger.disabled = true;
    errorAt('prepareError');
  }
  try {
    const result = await api('card', {serial});
    if (session !== token || (trigger && !trigger.isConnected)) return;
    if (typeof result.html !== 'string' || !result.html.trim()) throw new Error('Setup card unavailable. Check the handoff record.');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([result.html], {type:'text/html;charset=utf-8'}));
    link.download = serial + '-private-setup.html';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 15000);
  } catch (err) {
    if (session === token && (!trigger || trigger.isConnected)) errorAt(trigger ? 'prepareError' : 'queueError', err.message);
  } finally {
    if (trigger) trigger.disabled = false;
  }
}
function setWatcher(state, label, detail = '') {
  byId('queueState').dataset.state = state;
  put('queueState', label);
  put('watchDetail', detail);
}
async function refresh() {
  if (!token) return;
  if (busy) { queuedRefresh = true; return; }
  busy = true;
  const session = token;
  try {
    const q = await api('queue');
    if (session !== token) return;
    errorAt('queueError', q.fault ? 'Queue check failed. Inspect station permissions and any held records.' : '');
    if (q.fault) setWatcher('error', 'Queue needs attention');
    else if (q.watching === false) setWatcher('error', 'Watcher stopped', 'Reopen the station to resume automatic intake.');
    else if (q.watching !== true) setWatcher('unknown', 'Watcher status unavailable');
    else if (q.busy) setWatcher('active', 'Processing approved robots');
    else setWatcher('active', 'Watching queue');
    show('activity', !!(q.jobs.length || q.fault || q.busy || !q.watching ||
      ['importError','importNotice','queueError'].some(id => !byId(id).hidden)));
    show('empty', !q.jobs.length && !q.fault && !q.busy);
    const staged = q.jobs.some(job => job.status === 'Staged');
    const review = q.jobs.some(job => job.status === 'Review');
    errorAt('queueHint', review ? 'Review flagged cards before shipping.' : staged ? 'Staged units still need a hotspot test.' : '');
    const list = q.jobs.map(job => {
      const row = node('div',''), status = node('strong', job.status);
      row.className = 'job'; status.className = job.status;
      const date = new Date(job.received * 1000), time = node('time', date.toLocaleString());
      time.dateTime = date.toISOString();
      row.append(node('b', job.serial), status, time);
      if (job.card && job.status !== 'Review') {
        const button = node('button', 'Download card');
        button.className = 'quiet';
        button.onclick = () => downloadCard(job.serial);
        row.append(button);
      } else if (job.status === 'Held') {
        const help = node('a', 'Review a hold ↗');
        help.href = 'https://github.com/szwedk/viam-intake/blob/main/HANDOFF.md#held-or-interrupted';
        help.target = '_blank'; help.rel = 'noopener'; row.append(help);
      }
      return row;
    });
    byId('rows').replaceChildren(...list);
  } catch (err) {
    if (session !== token) return;
    show('activity'); setWatcher('error', 'Station disconnected');
    errorAt('queueError',err.message);
    show('empty', false); show('queueHint', false); put('rows', '');
  } finally {
    busy = false;
    if (queuedRefresh) { queuedRefresh = false; refresh(); }
  }
}
byId('refresh').onclick = refresh;
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && token) { refresh(); refreshDevices(); }
});

for (const btn of document.querySelectorAll('.close')) btn.onclick = () => btn.closest('dialog').close();
byId('autoDownload').onclick = () => { byId('autoSteps').open = true; };
byId('usbOpen').onclick = () => byId('usbDialog').showModal();
for (const [copy, command] of [['copy','command'], ['autoCopy','autoCommand'], ['g1dCopy','g1dCommand']]) {
  byId(copy).onclick = async () => {
    try { await navigator.clipboard.writeText(byId(command).textContent); put(copy,'Copied'); }
    catch { window.getSelection().selectAllChildren(byId(command)); put(copy,'Select & copy'); }
    setTimeout(() => put(copy,'Copy'), 2500);
  };
}

const cableDialog = byId('cableDialog');
const cableButtons = [...byId('cableModels').querySelectorAll('button')];
function openCable() {
  const ready = !!(profile.user && profile.key);
  show('cableDefaults', !ready);
  show('cableInstruction', ready);
  show('cableProgress', false);
  errorAt('cableError');
  for (const button of cableButtons) button.disabled = !ready;
  cableDialog.showModal();
}
byId('cableOpen').onclick = openCable;
byId('cableProfile').onclick = () => {
  cableDialog.close();
  returnToCable = true;
  authView('profile');
  field(auth, profile.user ? 'key' : 'user').focus();
};
for (const button of cableButtons) button.onclick = async () => {
  const session = token, model = button.dataset.model;
  if (!session || button.disabled) return;
  errorAt('cableError'); errorAt('deviceActionError'); errorAt('deviceNotice');
  for (const control of cableButtons) control.disabled = true;
  byId('cableOpen').disabled = true;
  clearPreparation();
  updatePrepareButtons();
  put('cableProgress', 'Pairing the ' + model + ' over Ethernet…'); show('cableProgress');
  try {
    const {message, id} = await api('cable', {model, pair:true});
    if (session !== token) return;
    if (!message) throw new Error('Pairing was not confirmed. Refresh connected robots before retrying.');
    cableDialog.close();
    errorAt('deviceNotice', message);
    pairedDevice = id || '';
    devicesChanged = true;
    refreshDevices();
  } catch (err) {
    if (session === token) errorAt(cableDialog.open ? 'cableError' : 'deviceActionError', err.message);
  } finally {
    show('cableProgress', false);
    byId('cableOpen').disabled = false;
    updatePrepareButtons();
    for (const control of cableButtons) control.disabled = false;
  }
};

const importDialog = byId('importDialog');
const manifestFile = byId('manifestFile');
const requiredFields = ['host','host_key','profile','model','serial','interface','device_id'];
const jobFields = [...requiredFields, 'user', 'identity'];
async function importPreview(job, defaults) {
  const key = job.host_key.trim().split(/\s+/)[1];
  let raw;
  try { raw = atob(key); } catch { raw = ''; }
  if (raw.length !== 51 || !raw.startsWith('\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20'))
    throw new Error('Check the verified Ed25519 public host key in the selected file.');
  const bytes = Uint8Array.from(raw, c => c.charCodeAt(0));
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  const fingerprint = 'SHA256:' + btoa(String.fromCharCode(...hash)).replace(/=+$/, '');
  const row = node('li','');
  row.append(node('strong', job.model + ' · ' + job.serial),
             node('span', (job.user ?? defaults.user) + '@' + job.host),
             node('span', 'Local key · ' + (job.identity ?? '~/.ssh/' + defaults.key)),
             node('span', 'Device · ' + job.device_id + ' · ' + job.interface),
             node('code', fingerprint));
  return row;
}
function robotCount(count) { return count + (count === 1 ? ' robot' : ' robots'); }
byId('importOpen').onclick = () => manifestFile.click();
manifestFile.onchange = async () => {
  const files = [...manifestFile.files], session = token, defaults = profile;
  manifestFile.value = '';
  if (!files.length || !session) return;
  errorAt('importError'); show('importNotice', false);
  show('activity');
  byId('importOpen').disabled = true;
  try {
    if (files.length > 100 || files.reduce((sum, file) => sum + file.size, 0) > 524288)
      throw new Error('Select up to 100 robots in JSON files totaling 512 KiB or less.');
    const jobs = [];
    for (const file of files) {
      let parsed;
      try { parsed = JSON.parse(await file.text()); }
      catch { throw new Error('Select a valid JSON manifest or a list of approved robots.'); }
      const items = Array.isArray(parsed) ? parsed : [parsed];
      if (!items.length || jobs.length + items.length > 100)
        throw new Error('Select a list of 1 to 100 approved robots.');
      for (const job of items) {
        // Only send the manifest fields. A local path references the SSH identity.
        if (!job || typeof job !== 'object' || Array.isArray(job) ||
            !Object.keys(job).every(key => jobFields.includes(key)) ||
            !requiredFields.every(key => Object.hasOwn(job, key)) ||
            !Object.values(job).every(v => typeof v === 'string' && v.trim() &&
              !v.includes('PRIVATE KEY-----') && !/[\p{Cc}\p{Cf}]/u.test(v)) ||
            !/^ssh-ed25519\s+/.test(job.host_key.trim()) ||
            ('identity' in job && !job.identity.startsWith('/')) ||
            !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(job.serial))
          throw new Error('Use approved station JSON with a verified SSH public host key. Never include private keys.');
        if ((!job.user && !defaults.user) || (!job.identity && !defaults.key))
          throw new Error('Set your SSH username and key filename in your operator profile, or include the username and absolute key path in the file.');
        jobs.push(job);
      }
    }
    if (session !== token) return;
    if (new Set(jobs.map(job => job.serial)).size !== jobs.length)
      throw new Error('Each robot serial must appear only once. Check the selected files.');
    if (new Blob([JSON.stringify({jobs})]).size > 524288)
      throw new Error('This batch exceeds 512 KiB. Select fewer robots.');
    const preview = await Promise.all(jobs.map(job => importPreview(job, defaults)));
    if (session !== token || defaults !== profile) return;
    // Leave omitted fields out of the request. The station resolves its own key directory.
    pendingImport = jobs;
    put('importTitle', 'Queue ' + robotCount(jobs.length) + '?');
    put('confirmImport', 'Queue ' + robotCount(jobs.length));
    byId('importList').replaceChildren(...preview);
    importDialog.showModal();
  } catch (err) {
    if (session === token) errorAt('importError', err.message);
  } finally { byId('importOpen').disabled = false; }
};
byId('cancelImport').onclick = () => importDialog.close();
importDialog.onclose = () => { pendingImport = null; put('importList', ''); };
byId('confirmImport').onclick = async () => {
  if (!pendingImport || !token) return;
  const jobs = pendingImport, session = token;
  pendingImport = null;
  importDialog.close();
  show('activity');
  byId('importOpen').disabled = true;
  try {
    const {queued} = await api('import', {jobs});
    if (session !== token) return;
    put('importNotice', 'Queued ' + robotCount(queued.length) + '.'); show('importNotice');
  } catch (err) {
    if (session === token) errorAt('importError', err.message);
  } finally {
    byId('importOpen').disabled = false;
    if (session === token) refresh();
  }
};

function resetCheck() {
  check = null; approve.reset();
  show('sshForm'); show('approveForm', false); put('sshTitle','Pair a robot'); errorAt('sshError');
}
byId('sshOpen').onclick = () => {
  requestId++; ssh.reset(); resetCheck();
  field(ssh,'profile').value = computer.value || selectedBrand().toLowerCase() + '-dev';
  field(ssh,'model').value = modelInput.value === 'other' ? otherInput.value : modelInput.value;
  field(ssh,'host').value = address.value;
  for (const key of ['user','key']) field(ssh,key).value = profile[key];
  byId('sshDialog').showModal();
};
field(ssh,'profile').onchange = event => {
  field(ssh,'model').value = ({'unitree-dev':'G1 EDU','h2-plus-pc2':'H2 Plus'})[event.target.value] || '';
};
byId('back').onclick = resetCheck;
function review(result) {
  check = result;
  const info = result.info;
  put('sshTitle', 'Review this computer');
  show('sshForm', false); show('approveForm');
  const fields = [['Unit', result.model + ' · ' + result.serial], ['Hostname', info.hostname],
    ['Board', info.board_model || info.cpu], ['Architecture', info.arch],
    ['Device ID', info.device_id], ['NetworkManager', info.nm_version]];
  byId('machine').replaceChildren(...fields.flatMap(([key,value]) => [node('dt',key),node('dd',value)]));
  field(approve,'interface').replaceChildren(...result.wifi.map(w => new Option(w.interface + ' · ' + w.state, w.interface)));
  byId('sshDialog').scrollTop = 0;
  field(approve,'interface').focus();
}
for (const form of [ssh, approve]) form.addEventListener('submit', async event => {
  event.preventDefault();
  const button = event.submitter || form.querySelector('[type=submit]');
  const label = button.textContent, session = token;
  const isPair = button === byId('pairOnly'), firstStep = form === ssh;
  const started = ++requestId;
  errorAt('sshError');
  const data = firstStep ? {...values(ssh),verified:field(ssh,'verified').checked} :
    {...values(approve),probe:check.probe,serial:check.serial};
  if (firstStep && !isPair && !data.serial.trim()) {
    const serial = field(ssh, 'serial');
    serial.setCustomValidity('Enter the chassis serial to check for installation.');
    serial.reportValidity();
    serial.setCustomValidity('');
    return;
  }
  button.textContent = isPair ? 'Pairing…' : firstStep ? 'Checking…' : 'Queuing…';
  byId('sshOpen').disabled = true;
  for (const el of form.elements) el.disabled = true;
  try {
    const result = await api(isPair ? 'pair' : firstStep ? 'probe' : 'approve', data);
    if (token !== session || requestId !== started) return;
    if (isPair) {
      byId('sshDialog').close(); ssh.reset(); resetCheck();
      errorAt('deviceActionError');
      errorAt('deviceNotice', result.message);
      byId('devicesTitle').scrollIntoView({block:'start'});
      devicesChanged = true;
      refreshDevices();
    } else if (firstStep) { if (byId('sshDialog').open) review(result); }
    else { byId('sshDialog').close(); ssh.reset(); resetCheck(); await refresh(); }
  } catch (err) {
    if (token !== session || requestId !== started) return;
    if (!firstStep) resetCheck();
    if (!byId('sshDialog').open) { errorAt('deviceActionError',err.message); return; }
    errorAt('sshError',err.message);
    byId('sshError').scrollIntoView({block:'nearest'});
  } finally {
    byId('sshOpen').disabled = false;
    for (const el of form.elements) el.disabled = false;
    button.textContent = label;
  }
});

async function start() {
  const health = await (await fetch('/health')).json();
  if (health.station !== 'robostore-intake') throw new Error('Wrong station');
  put('version', 'Local station · v' + health.version);
  if (!health.registered) {
    if (bootstrap) sessionStorage.setItem('setup',bootstrap);
    authView('register'); return;
  }
  bootstrap = '';
  sessionStorage.removeItem('setup');
  if (token) {
    try { dashboard((await api('me')).profile); return; }
    catch { clearSession(); }
  }
  authView('login');
}
start().catch(() => put('loading','Station unavailable. Reopen RoboStore Intake on this computer.'));
