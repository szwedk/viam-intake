'use strict';
const byId = id => document.getElementById(id);
const show = (id, visible = true) => { byId(id).hidden = !visible; };
const put = (id, value) => { byId(id).textContent = value; };
const errorAt = (id, message = '') => { put(id, message); show(id, !!message); };
const auth = byId('authForm'), ssh = byId('sshForm'), approve = byId('approveForm');
const field = (form, name) => form.elements.namedItem(name);
const values = form => Object.fromEntries(new FormData(form));
let mode, profile, check, polling, busy = false, requestId = 0;
let pendingImport = null, queuedRefresh = false, returnToCable = false;
let deviceTimer, deviceRequest = null, lastDevices = '', devicesChanged = false;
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
  profile = check = null;
  returnToCable = false;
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
  put('authIntro', edit ? 'These defaults fill in each new SSH check. The robot address and public key are verified separately.' :
    login ? 'Use the local operator profile you created on this computer.' :
      'Create a local operator profile. Customers use their own Viam accounts.');
  put('authAction', edit ? 'Save profile' : login ? 'Sign in' : 'Create profile');
  put('passwordText', login ? 'Local password' : 'Create a local password');
  const needsLink = mode === 'register' && !bootstrap;
  errorAt('authError', needsLink ? 'Open the app’s setup link to begin. On this computer, open ~/.robostore-viam/setup.html or launch the app again.' : '');
  byId('authAction').disabled = needsLink;
  document.title = byId('authTitle').textContent + ' · RoboStore';
}

function dashboard(user) {
  profile = user;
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
  deviceRequest = null;
  devicesChanged = false;
  lastDevices = '';
  put('deviceList', '');
  put('deviceScan', '');
  show('deviceEmpty', false);
  for (const id of ['deviceError','deviceActionError','deviceNote','deviceNotice']) errorAt(id);
  setDeviceBusy(false);
}
function setDeviceBusy(pending) {
  byId('refreshDevices').disabled = pending;
  byId('deviceList').setAttribute('aria-busy', String(pending));
  for (const button of byId('deviceList').querySelectorAll('button')) button.disabled = pending;
}
function deviceCard(device) {
  const card = node('article', ''), info = node('div',''), heading = node('div','');
  const verified = device.verified === true;
  card.className = verified ? 'device' : 'device unverified';
  info.className = 'deviceInfo';
  heading.className = 'deviceIdentity';
  const identity = node('span', verified ? 'Verified' : 'Needs verification');
  identity.className = 'deviceVerification';
  heading.append(node('h2', device.label || device.model || device.host), identity);
  const connection = node('p', [device.transport, device.host, device.interface].filter(Boolean).join(' · '));
  connection.className = 'deviceConnection';
  info.append(heading, connection);
  const detail = device.detail || (!verified ? 'Verify the computer’s identity before installing.' : '');
  if (detail) {
    const status = node('p', detail);
    status.className = 'deviceDetail';
    info.append(status);
  }
  card.append(info);
  if (device.actions?.length) {
    const actions = node('div','');
    actions.className = 'deviceActions';
    device.actions.forEach((action, index) => {
      const button = node('button', action.label);
      button.className = index === 0 ? 'primary' : 'secondary';
      button.onclick = () => runDeviceAction(device, action);
      actions.append(button);
    });
    card.append(actions);
  }
  return card;
}
async function refreshDevices() {
  if (!token || byId('home').hidden || document.hidden || deviceRequest) return;
  const request = deviceRequest = new AbortController();
  setDeviceBusy(true);
  devicesChanged = false;
  put('deviceScan', 'Checking Ethernet and Wi-Fi…');
  try {
    const result = await api('devices', {}, request.signal);
    if (request !== deviceRequest) return;
    if (!Array.isArray(result.devices)) throw new Error('Could not read connected robots. Refresh to try again.');
    const snapshot = JSON.stringify(result.devices);
    if (snapshot !== lastDevices) {
      byId('deviceList').replaceChildren(...result.devices.map(deviceCard));
      lastDevices = snapshot;
    }
    show('deviceEmpty', result.devices.length === 0);
    errorAt('deviceNote', result.note || '');
    errorAt('deviceError');
    put('deviceScan', 'Ethernet and Wi-Fi · Checks every 15 seconds');
  } catch (err) {
    if (request !== deviceRequest) return;
    lastDevices = '';
    put('deviceList','');
    show('deviceEmpty', false);
    errorAt('deviceNote');
    put('deviceScan', 'Device check unavailable');
    errorAt('deviceError', err.message);
  } finally {
    if (request === deviceRequest) {
      deviceRequest = null;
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
      put('deviceScan', 'Ethernet and Wi-Fi · Checks every 15 seconds');
      if (completed || devicesChanged) refreshDevices();
      if (completed) refresh();
    }
  }
}
byId('refreshDevices').onclick = refreshDevices;

async function downloadCard(serial) {
  const session = token;
  try {
    const result = await api('card', {serial});
    if (session !== token) return;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([result.html], {type:'text/html;charset=utf-8'}));
    link.download = serial + '-private-setup.html';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 15000);
  } catch (err) { errorAt('queueError', err.message); }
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
    else setWatcher('active', 'Automatic intake on', 'Checks approved robots every 30 seconds.');
    show('empty', !q.jobs.length && !q.fault);
    show('queueHint', q.jobs.some(job => job.status === 'Staged'));
    const list = q.jobs.map(job => {
      const row = node('div',''), status = node('strong', job.status);
      row.className = 'job'; status.className = job.status;
      const date = new Date(job.received * 1000), time = node('time', date.toLocaleString());
      time.dateTime = date.toISOString();
      row.append(node('b', job.serial), status, time);
      if (job.card) {
        const button = node('button', 'Save private card');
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
    setWatcher('error', 'Station disconnected');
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
  errorAt('cableError'); errorAt('importError'); show('importNotice', false);
  for (const control of cableButtons) control.disabled = true;
  byId('cableOpen').disabled = true;
  put('cableProgress', 'Checking the ' + model + ' over Ethernet…'); show('cableProgress');
  try {
    const {queued} = await api('cable', {model});
    if (session !== token) return;
    if (!Array.isArray(queued) || queued.length !== 1 || !queued[0])
      throw new Error('Could not confirm the job. Check the queue before trying again.');
    cableDialog.close();
    put('importNotice', 'Queued ' + model + ' · ' + queued[0] + '.'); show('importNotice');
  } catch (err) {
    if (session === token) errorAt(cableDialog.open ? 'cableError' : 'importError', err.message);
  } finally {
    show('cableProgress', false);
    byId('cableOpen').disabled = false;
    for (const control of cableButtons) control.disabled = false;
    if (session === token) refresh();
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
  show('sshForm'); show('approveForm', false); put('sshTitle','Check a computer'); errorAt('sshError');
}
byId('sshOpen').onclick = () => {
  requestId++; ssh.reset(); resetCheck();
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
