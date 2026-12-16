'use strict';
const byId = id => document.getElementById(id);
const show = (id, visible = true) => { byId(id).hidden = !visible; };
const put = (id, value) => { byId(id).textContent = value; };
const errorAt = (id, message = '') => { put(id, message); show(id, !!message); };
const auth = byId('authForm'), ssh = byId('sshForm'), approve = byId('approveForm');
const field = (form, name) => form.elements.namedItem(name);
const values = form => Object.fromEntries(new FormData(form));
let mode, profile, check, polling, busy = false, requestId = 0;
let token = sessionStorage.getItem('intake') || '';
let bootstrap = location.hash.slice(1) || sessionStorage.getItem('setup') || '';
history.replaceState(null, '', location.pathname);

async function api(action, fields = {}) {
  const session = action === 'register' ? bootstrap : token;
  let response;
  try {
    response = await fetch('/api/' + action, {
      method:'POST', headers:{'Content-Type':'application/json', 'X-Intake-Session':session},
      body:JSON.stringify(fields)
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
  token = bootstrap = '';
  profile = check = null;
  sessionStorage.removeItem('intake');
  sessionStorage.removeItem('setup');
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  for (const f of [auth, ssh, approve]) f.reset();
  for (const id of ['stationName','machine','rows','profileOpen','queueState']) put(id, '');
  field(approve, 'interface').replaceChildren();
  for (const id of ['sshError','queueError']) errorAt(id);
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
      'Create a local operator profile for this computer. Customers use their own Viam accounts.');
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
  document.title = 'Receive a robot · RoboStore';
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
  } catch (err) { errorAt('authError', err.message); }
  finally { field(auth,'password').value = ''; byId('authAction').disabled = false; }
});
byId('profileOpen').onclick = () => authView('profile');
byId('cancelEdit').onclick = () => dashboard(profile);
byId('logout').onclick = async () => {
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
async function refresh() {
  if (busy || !token) return;
  busy = true;
  const session = token;
  try {
    const q = await api('queue');
    if (session !== token) return;
    errorAt('queueError', q.fault ? 'Queue check failed. Inspect station permissions and any held records.' : '');
    put('queueState', q.busy ? 'Processing' : 'Watching for approvals');
    show('empty', !q.jobs.length); show('queueHint', !!q.jobs.length);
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
  } catch (err) { put('queueState', 'Disconnected'); errorAt('queueError',err.message); }
  finally { busy = false; }
}
byId('refresh').onclick = refresh;
document.addEventListener('visibilitychange', () => { if (!document.hidden && token) refresh(); });

for (const btn of document.querySelectorAll('.close')) btn.onclick = () => btn.closest('dialog').close();
byId('usbOpen').onclick = () => byId('usbDialog').showModal();
byId('copy').onclick = async () => {
  try { await navigator.clipboard.writeText(byId('command').textContent); put('copy','Copied'); }
  catch { window.getSelection().selectAllChildren(byId('command')); put('copy','Select & copy'); }
  setTimeout(() => put('copy','Copy'), 2500);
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
  const button = form.querySelector('[type=submit]'), label = button.textContent, session = token;
  const isProbe = form === ssh;
  const started = ++requestId;
  errorAt('sshError');
  const data = isProbe ? {...values(ssh),verified:field(ssh,'verified').checked} :
    {...values(approve),probe:check.probe,serial:check.serial};
  button.textContent = isProbe ? 'Checking…' : 'Queuing…';
  byId('sshOpen').disabled = true;
  for (const el of form.elements) el.disabled = true;
  try {
    const result = await api(isProbe ? 'probe' : 'approve', data);
    if (token !== session || requestId !== started) return;
    if (isProbe) { if (byId('sshDialog').open) review(result); }
    else { byId('sshDialog').close(); ssh.reset(); resetCheck(); await refresh(); }
  } catch (err) {
    if (token !== session || requestId !== started) return;
    if (!isProbe) resetCheck();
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
