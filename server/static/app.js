const API = '/api/v1';
const $ = selector => document.querySelector(selector);
const state = { devices: [], releases: [], tab: 'devices', detailId: null, remoteSession: null };
const fileState = {
  receive: { path: '', selected: null, seq: 0 },
  server: { path: '', selected: null, seq: 0 },
  dest: { path: '', seq: 0 }
};
const pickerState = { path: '', selected: null, seq: 0 };
let dashboardBlocked = false;
let remoteStarting = false;
let remoteCardsSignature = '';
const statusNames = { online: 'Online', offline: 'Offline', pending: 'Đang chờ', running: 'Đang chạy', staged: 'Đang cài', completed: 'Hoàn tất', failed: 'Thất bại', rolled_back: 'Đã hoàn nguyên', requested: 'Đang kết nối', active: 'Đang hoạt động', ended: 'Đã kết thúc', expired: 'Hết hạn' };

function el(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined && content !== null) node.textContent = String(content);
  return node;
}
function button(label, className, click) {
  const node = el('button', className, label);
  node.type = 'button';
  node.addEventListener('click', click);
  return node;
}
function status(value) {
  return el('span', 'status ' + value, statusNames[value] || value || 'Không rõ');
}
function notice(message, success = false) {
  const box = $('#notice');
  if (box.hidePopover && box.matches(':popover-open')) box.hidePopover();
  box.textContent = message;
  box.className = success ? 'notice success' : 'notice';
  box.hidden = false;
  if (box.showPopover) box.showPopover();
  clearTimeout(notice.timer);
  notice.timer = setTimeout(() => {
    if (box.hidePopover && box.matches(':popover-open')) box.hidePopover();
    box.hidden = true;
  }, 5500);
}
async function request(path, options = {}) {
  const response = await fetch(API + path, options);
  const text = await response.text();
  let data;
  try { data = text ? JSON.parse(text) : {}; } catch { data = text; }
  if (!response.ok) {
    const detail = data && data.detail;
    throw new Error(typeof detail === 'string' ? detail : `Lỗi ${response.status}`);
  }
  return data;
}
async function act(fn, success) {
  try {
    await fn();
    if (success) notice(success, true);
  } catch (error) { notice(error.message || String(error)); }
}
function deviceName(id) { return state.devices.find(d => d.id === id)?.name || `Máy #${id}`; }
async function loadTimeSync() {
  const data = await request('/time-sync');
  const labels = {queued:'Chờ máy trạm', running:'Đang đặt giờ', success:'Thành công', failed:'Thất bại'};
  const rows = data.jobs.map(job => {
    const row = el('div', 'time-sync-row');
    row.append(el('strong', '', deviceName(job.device)), el('span', '', labels[job.status] || job.status),
      el('small', '', job.detail || '—'));
    return row;
  });
  $('#timeSyncResults').replaceChildren(...(rows.length ? rows : [el('p', 'time-sync-empty', 'Chưa có lượt đặt giờ.') ]));
}
function formatPercent(value) { return value == null ? '—' : `${Math.round(value)}%`; }
function meter(value) {
  if (value == null) return el('span', '', '—');
  const wrap = el('span', 'meter');
  const track = el('span', 'meter-track' + (value >= 85 ? ' warn' : ''));
  const bar = el('span');
  bar.style.width = `${Math.max(0, Math.min(100, value))}%`;
  track.append(bar, el('span'));
  wrap.append(track, el('span', '', formatPercent(value)));
  return wrap;
}
function stat(label, value, sub, icon, color) {
  const card = el('div', 'stat-card ' + color);
  card.append(el('span', 'stat-label', label), el('span', 'stat-icon', icon), el('strong', '', value), el('span', 'stat-sub', sub));
  return card;
}
function renderSummary() {
  const total = state.devices.length;
  const online = state.devices.filter(d => d.online).length;
  const updating = state.devices.filter(d => d.update_needed).length;
  $('#summary').replaceChildren(
    stat('Tổng máy trạm', total, 'Đã kết nối với Server', '▣', 'blue'),
    stat('Đang hoạt động', online, 'Kết nối bình thường', '●', ''),
    stat('Ngoại tuyến', total - online, 'Chưa gửi heartbeat', '◌', 'red'),
    stat('Cần cập nhật', updating, 'Phiên bản khác Server', '↻', 'amber')
  );
}
function renderDevices() {
  const q = $('#search').value.trim().toLocaleLowerCase();
  const filter = $('#filter').value;
  const visible = state.devices.filter(d =>
    (!filter || (d.online ? 'Online' : 'Offline') === filter) &&
    (!q || [d.name, d.hostname, d.ip, d.os].some(v => String(v || '').toLocaleLowerCase().includes(q)))
  );
  $('#deviceCount').textContent = `${visible.length} / ${state.devices.length} máy trạm`;
  const rows = visible.map(d => {
    const tr = el('tr');
    const name = el('td');
    const identity = el('div', 'device-name');
    const data = el('div');
    data.append(el('div', '', d.name), el('div', 'device-meta', d.ip || d.hostname || 'Chưa có IP'));
    identity.append(el('span', 'device-avatar', '▣'), data);
    name.append(identity);
    const version = el('td', '', d.agent_version || '—');
    if (d.update_needed) version.append(el('div', 'device-meta', 'Có bản khác trên Server'));
    const action = el('td');
    action.append(button('Chi tiết →', 'table-action', () => openDetail(d.id)));
    tr.append(name, el('td'), el('td'), el('td'), el('td'), version, action);
    tr.children[1].append(status(d.online ? 'online' : 'offline'));
    tr.children[2].append(meter(d.cpu));
    tr.children[3].append(meter(d.ram));
    tr.children[4].append(meter(d.disk));
    return tr;
  });
  $('#deviceRows').replaceChildren(...rows);
  $('#deviceEmpty').hidden = visible.length > 0;
}
function updateDeviceSelects() {
  document.querySelectorAll('select.devices').forEach(select => {
    const previous = select.value;
    const options = state.devices.map(d => {
      const option = el('option', '', d.name + (d.online ? '' : ' · Offline'));
      option.value = String(d.id);
      return option;
    });
    select.replaceChildren(...options);
    if (options.some(o => o.value === previous)) select.value = previous;
  });
}
async function refreshDevices() {
  state.devices = await request('/devices');
  renderSummary();
  renderDevices();
  updateDeviceSelects();
  if (state.tab === 'remote' && !state.remoteSession) renderRemoteCards();
  $('#updateTime').textContent = `Cập nhật lúc ${new Date().toLocaleTimeString('vi-VN')}`;
  if (state.detailId && !$('#detail').hidden) await openDetail(state.detailId);
}
function listItem(title, subtitle, kind, actions = []) {
  const row = el('div', 'list-item');
  const left = el('div');
  left.append(el('div', 'list-primary', title), el('div', 'list-secondary', subtitle));
  const right = el('div', 'list-right');
  right.append(status(kind), ...actions);
  row.append(left, right);
  return row;
}
function emptyList(target, message) { target.replaceChildren(el('div', 'list-empty', message)); }
function parentPath(path, machine) {
  if (!path) return '';
  if (machine && (path === '/' || /^[A-Za-z]:\/$/.test(path))) return '';
  const cut = path.lastIndexOf('/');
  if (cut < 0) return '';
  if (machine && cut === 0) return '/';
  if (machine && cut === 2) return path.slice(0, 3);
  return path.slice(0, cut);
}
function prettySize(size) {
  if (size == null) return '';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}
function updateFileActions() {
  const receive = fileState.receive.selected;
  const source = fileState.server.selected;
  const destination = fileState.dest.path;
  $('#serverSelection').textContent = source ? source.path : 'Chưa chọn file';
  $('#serverSelection').title = source ? source.path : '';
  $('#openServerPicker').textContent = source ? 'Đổi file từ máy Server' : 'Chọn file từ máy Server';
  $('#receiveSelection').textContent = receive ? `File: ${receive.path}` : 'Chưa chọn file';
  $('#receiveAction').disabled = receive?.kind !== 'file' || !$('#fileDevice').value;
  $('#sendSelection').textContent = source && destination ? `${destination.replace(/\/$/, '')}/${source.name}` : 'Chọn file và thư mục đích';
  $('#sendSelection').title = $('#sendSelection').textContent;
  $('#sendAction').disabled = !source || !destination || !$('#fileDevice').value;
}
function renderExplorer(which, listing) {
  const current = fileState[which];
  current.path = listing.path;
  if (which !== 'dest') current.selected = null;
  const machine = which !== 'server';
  $(`#${which}Path`).textContent = listing.path || (machine ? 'Ổ đĩa máy trạm' : 'Thư mục gốc trên Server');
  $(`#${which}Up`).disabled = !listing.path;
  const target = $(`#${which}Entries`);
  const entries = listing.entries.filter(item => which !== 'dest' || item.kind === 'directory');
  if (!entries.length) {
    target.replaceChildren(el('div', 'explorer-empty', listing.truncated ? 'Quá nhiều mục để hiển thị.' : 'Thư mục trống.'));
    updateFileActions();
    return;
  }
  target.replaceChildren(...entries.map(item => {
    const row = el('div', 'explorer-row');
    const name = button('', 'explorer-name', () => {
      if (item.kind === 'directory') act(() => loadExplorer(which, item.path));
      else if (which !== 'dest') { current.selected = item; markSelection(which, item.path); updateFileActions(); }
    });
    name.dataset.path = item.path;
    name.append(el('span', 'explorer-icon ' + item.kind, item.kind === 'directory' ? '▣' : '▤'),
      el('span', 'explorer-filename', item.name));
    row.append(name, el('span', 'explorer-size', prettySize(item.size)));
    return row;
  }));
  if (listing.truncated) target.append(el('div', 'explorer-empty', 'Thư mục có hơn 500 mục; hiện 500 mục đầu.'));
  updateFileActions();
}
function markSelection(which, path) {
  document.querySelectorAll(`#${which}Entries .explorer-row`).forEach(row => {
    const selected = row.querySelector('.explorer-name')?.dataset.path === path;
    row.classList.toggle('selected', selected);
  });
}
async function loadExplorer(which, path) {
  const current = fileState[which];
  const seq = ++current.seq;
  current.path = '';
  if (which !== 'dest') current.selected = null;
  updateFileActions();
  const target = $(`#${which}Entries`);
  target.replaceChildren(el('div', 'explorer-empty', 'Đang đọc thư mục…'));
  let listing;
  try {
  if (which === 'server') {
    listing = await request(`/server-files?path=${encodeURIComponent(path)}`);
  } else {
    const deviceId = Number($('#fileDevice').value);
    if (!deviceId) { target.replaceChildren(el('div', 'explorer-empty', 'Chưa có máy trạm.')); return; }
    const job = await request(`/devices/${deviceId}/browse`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) });
    for (let tries = 0; tries < 70; tries++) {
      await new Promise(resolve => setTimeout(resolve, 500));
      if (current.seq !== seq || Number($('#fileDevice').value) !== deviceId) return;
      const result = await request(`/browse/${encodeURIComponent(job.id)}`);
      if (result.status === 'failed') throw new Error(result.error || 'Không đọc được thư mục máy trạm');
      if (result.status === 'completed') { listing = result; break; }
    }
    if (!listing) throw new Error('Máy trạm chưa phản hồi');
  }
  if (current.seq === seq) renderExplorer(which, listing);
  } catch (error) {
    if (current.seq === seq) target.replaceChildren(el('div', 'explorer-empty', error.message || 'Không đọc được thư mục.'));
    throw error;
  }
}
async function loadFileBrowsers() {
  await Promise.all([loadExplorer('receive', fileState.receive.path),
    loadExplorer('dest', fileState.dest.path)]);
}
function updatePickerSelection() {
  $('#pickerSelection').textContent = pickerState.selected ? pickerState.selected.name : 'Chưa chọn file';
  $('#confirmServerPicker').disabled = !pickerState.selected;
  markSelection('server', pickerState.selected?.path);
}
async function loadServerPicker(path, selected = null) {
  const seq = ++pickerState.seq;
  pickerState.selected = null;
  updatePickerSelection();
  const target = $('#serverEntries');
  target.replaceChildren(el('div', 'explorer-empty', 'Đang đọc thư mục…'));
  $('#serverUp').disabled = true;
  try {
    const listing = await request(`/server-disks?path=${encodeURIComponent(path)}`);
    if (seq !== pickerState.seq) return;
    pickerState.path = listing.path;
    pickerState.selected = selected;
    $('#serverPath').textContent = listing.path || 'Ổ đĩa Server';
    $('#serverPath').title = listing.path || 'Ổ đĩa Server';
    $('#serverUp').disabled = !listing.path;
    const rows = listing.entries.map(item => {
      const row = el('div', 'explorer-row');
      const name = button('', 'explorer-name', () => {
        if (item.kind === 'directory') loadServerPicker(item.path);
        else { pickerState.selected = item; updatePickerSelection(); }
      });
      name.dataset.path = item.path;
      name.append(el('span', 'explorer-icon ' + item.kind, item.kind === 'directory' ? '▣' : '▤'),
        el('span', 'explorer-filename', item.name));
      row.append(name, el('span', 'explorer-size', prettySize(item.size)));
      return row;
    });
    target.replaceChildren(...(rows.length ? rows : [el('div', 'explorer-empty', 'Thư mục trống.')]));
    if (listing.truncated) target.append(el('div', 'explorer-empty', 'Thư mục có hơn 500 mục; hiện 500 mục đầu.'));
    updatePickerSelection();
  } catch (error) {
    if (seq !== pickerState.seq) return;
    target.replaceChildren(el('div', 'explorer-empty', error.message || 'Không đọc được thư mục Server.'));
  }
}
function openServerPicker() {
  const selected = fileState.server.selected;
  $('#serverPicker').showModal();
  loadServerPicker(selected ? parentPath(selected.path, true) : '', selected);
}
async function loadUpdates() {
  const [releases, jobs, source] = await Promise.all([request('/releases'), request('/updates'), request('/releases/source')]);
  state.releases = releases;
  $('#sourceVersion').textContent = source.version ? `v${source.version}` : 'Chưa sẵn sàng';
  $('#sourceState').textContent = source.error || 'Sửa mã trong thư mục client trên Server, tăng VERSION trong client/version.py, rồi bấm nút bên dưới.';
  $('#publishLocal').disabled = Boolean(source.error);
  const latest = new Map();
  for (const r of releases) if (!latest.has(r.platform)) latest.set(r.platform, r);
  const releaseRows = [...latest.values()].map(r => {
    const row = el('div', 'release-row');
    row.append(el('strong', '', `v${r.version}`), el('small', '', `${r.platform} · ${Math.round(r.size / 1024)} KB`));
    return row;
  });
  $('#releaseList').replaceChildren(...(releaseRows.length ? releaseRows : [el('div', 'release-empty', 'Chưa có bản phát hành. Sửa mã Client và bấm cập nhật phiên bản.')]));
  const target = $('#updateList');
  if (!jobs.length) return emptyList(target, 'Chưa có lượt cập nhật. Máy trạm sẽ tự kiểm tra phiên bản.');
  const releaseById = new Map(releases.map(r => [r.id, r]));
  target.replaceChildren(...jobs.map(j => listItem(`${deviceName(j.device_id)} · v${releaseById.get(j.release_id)?.version || '—'}`,
    j.error || `Mã công việc ${j.id.slice(0, 8)}`, j.status)));
}
function renderRemoteCards() {
  const query = $('#remoteSearch').value.trim().toLocaleLowerCase();
  const devices = state.devices.filter(d => [d.name, d.hostname, d.ip].some(v =>
    String(v || '').toLocaleLowerCase().includes(query)));
  const signature = JSON.stringify([devices.map(d => [d.id, d.name, d.hostname, d.ip, d.online]), query, remoteStarting, state.devices.length]);
  if (signature === remoteCardsSignature) return;
  remoteCardsSignature = signature;
  $('#remoteCount').textContent = `${devices.length} / ${state.devices.length} máy trạm · ${devices.filter(d => d.online).length} online`;
  const cards = devices.map(d => {
    const card = el('article', 'remote-machine-card');
    const head = el('div', 'remote-card-head');
    const icon = el('span', 'remote-pc-icon');
    icon.setAttribute('aria-hidden', 'true');
    icon.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>';
    head.append(icon, status(d.online ? 'online' : 'offline'));
    const info = el('div', 'remote-card-info');
    info.append(el('strong', '', d.name), el('small', '', d.ip || d.hostname || 'Chưa có IP'));
    const start = button('Điều khiển →', 'remote-card-start', () => act(() => startRemote(d.id)));
    start.disabled = !d.online || remoteStarting;
    card.append(head, info, start);
    return card;
  });
  $('#remoteCards').replaceChildren(...(cards.length ? cards : [el('p', 'remote-empty', 'Không có máy trạm phù hợp.')]));
}
async function startRemote(id) {
  if (remoteStarting) return;
  remoteStarting = true;
  renderRemoteCards();
  try {
    const session = await request(`/devices/${id}/remote-sessions`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode: 'control' }) });
    state.remoteSession = session.id;
    await loadRemote();
  } finally {
    remoteStarting = false;
    renderRemoteCards();
  }
}
async function loadRemote() {
  const sessions = await request('/remote-sessions');
  const live = sessions.filter(s => s.status === 'requested' || s.status === 'active');
  const session = live.find(s => s.id === state.remoteSession) || live[0] || null;
  const frame = $('#remoteFrame');
  if (!session) {
    state.remoteSession = null;
    if (frame.getAttribute('src') !== 'about:blank') frame.src = 'about:blank';
    $('#remoteSessionPanel').hidden = true;
    $('#remotePicker').hidden = false;
    $('.remote-console').classList.remove('is-connected');
    renderRemoteCards();
    return;
  }
  if (frame.dataset.session !== session.id || $('#remoteSessionPanel').hidden) {
    frame.src = `/remote/${encodeURIComponent(session.id)}?embedded=1`;
    frame.dataset.session = session.id;
  }
  state.remoteSession = session.id;
  const device = state.devices.find(d => d.id === session.device_id);
  $('#remoteMachineName').textContent = deviceName(session.device_id);
  $('#remoteMachineIp').textContent = device?.ip || device?.hostname || '';
  $('#remoteStatus').textContent = statusNames[session.status] || session.status;
  $('#remotePicker').hidden = true;
  $('#remoteSessionPanel').hidden = false;
  $('.remote-console').classList.add('is-connected');
}
function fact(label, value) {
  const card = el('div', 'fact');
  card.append(el('small', '', label), el('strong', '', value || '—'));
  return card;
}
function drawChart(canvas, metrics) {
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, rect.width * scale);
  canvas.height = Math.max(1, rect.height * scale);
  const ctx = canvas.getContext('2d');
  ctx.scale(scale, scale);
  const w = rect.width, h = rect.height;
  ctx.strokeStyle = '#e8edf3';
  ctx.lineWidth = 1;
  for (const v of [0, 25, 50, 75, 100]) {
    const y = h - 6 - v / 100 * (h - 12);
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }
  const points = metrics.slice(0, 50).reverse();
  if (points.length < 2) return;
  for (const [key, color] of [['cpu', '#16b99a'], ['ram', '#3978d4'], ['disk', '#e4a541']]) {
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.beginPath();
    points.forEach((p, i) => {
      const x = i / (points.length - 1) * w;
      const y = h - 6 - Math.max(0, Math.min(100, p[key] || 0)) / 100 * (h - 12);
      if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    });
    ctx.stroke();
  }
}
async function patchDevice(id, fields, message) {
  await request(`/devices/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(fields) });
  await refreshDevices();
  notice(message, true);
}
async function deleteDevice(id, name) {
  if (!confirm(`Xóa hẳn ${name} khỏi Server? Lịch sử tác vụ của máy sẽ bị xóa. File đã nhận về Server được giữ lại. Máy trạm cần cài lại Agent để kết nối.`)) return;
  await act(async () => {
    await request(`/devices/${id}`, { method: 'DELETE' });
    closeDetail();
    await refreshDevices();
    notice('Đã xóa thiết bị khỏi Server.', true);
  });
}
async function openDetail(id) {
  const [d, metrics] = await Promise.all([request(`/devices/${id}`), request(`/devices/${id}/metrics`)]);
  state.detailId = id;
  const panel = $('#detail');
  const top = el('div', 'detail-top');
  const title = el('div');
  title.append(el('div', 'eyebrow', 'CHI TIẾT MÁY TRẠM'), el('h2', '', d.name));
  top.append(title, button('×', 'close-button', closeDetail));
  const facts = el('div', 'detail-facts');
  facts.append(fact('Tên máy', d.hostname), fact('IP', d.ip), fact('Hệ điều hành', d.os), fact('Agent', d.agent_version),
    fact('CPU', formatPercent(d.cpu)), fact('RAM', formatPercent(d.ram)), fact('Disk', formatPercent(d.disk)),
    fact('Lần kết nối', d.last_seen ? new Date(d.last_seen).toLocaleString('vi-VN') : '—'));
  const chart = el('div', 'detail-chart');
  chart.append(el('h3', '', 'Tài nguyên gần đây'));
  const canvas = el('canvas');
  chart.append(canvas);
  const legend = el('div', 'legend');
  for (const [label, color] of [['CPU', '#16b99a'], ['RAM', '#3978d4'], ['Disk', '#e4a541']]) {
    const item = el('span', '', label); item.style.setProperty('--color', color); legend.append(item);
  }
  chart.append(legend);
  const actions = el('div', 'detail-actions');
  actions.append(button('Đổi tên', 'secondary-button', () => {
    const value = prompt('Tên máy trạm mới', d.name);
    if (value && value.trim() !== d.name) act(() => patchDevice(id, { name: value.trim() }, 'Đã đổi tên máy trạm.'));
  }));
  actions.append(button('Xóa thiết bị', 'secondary-button danger', () => deleteDevice(id, d.name)));
  panel.replaceChildren(top, el('div', 'detail-status'), facts, chart, actions);
  panel.querySelector('.detail-status').append(status(d.online ? 'online' : 'offline'));
  if (d.update_needed) panel.querySelector('.detail-status').append(el('span', 'device-meta', ' · Đang chờ máy trạm đồng bộ phiên bản'));
  panel.hidden = false;
  $('#detailShade').hidden = false;
  drawChart(canvas, metrics);
}
function closeDetail() { $('#detail').hidden = true; $('#detailShade').hidden = true; state.detailId = null; }
async function showTab(name) {
  state.tab = name;
  for (const tab of document.querySelectorAll('.tab')) tab.hidden = tab.id !== name;
  for (const nav of document.querySelectorAll('.nav-item')) {
    const active = nav.dataset.tab === name;
    nav.classList.toggle('active', active);
    if (active) nav.setAttribute('aria-current', 'page'); else nav.removeAttribute('aria-current');
  }
  await act(async () => {
    if (name === 'automation') await loadAutomation();
    if (name === 'files') await loadFileBrowsers();
    if (name === 'updates') await loadUpdates();
    if (name === 'remote') await loadRemote();
  });
}
function bind() {
  $('#syncTime').addEventListener('click', () => act(async () => {
    const config = await request('/time-sync');
    if (!config.configured) throw new Error('Chưa cấu hình SFC trong server/time_sync.ini');
    if (!confirm('Đặt giờ theo SFC cho tất cả máy trạm đã đăng ký? Máy ngoại tuyến sẽ nhận lệnh khi kết nối lại.')) return;
    const result = await request('/time-sync', {method:'POST'});
    $('#timeSyncPanel').hidden = false;
    await loadTimeSync();
    notice(`Đã gửi lệnh đặt giờ cho ${result.queued} máy.`, true);
  }));
  $('#closeTimeSync').addEventListener('click', () => { $('#timeSyncPanel').hidden = true; });
  $('#openSettings').addEventListener('click', () => act(async () => {
    const policy = await request('/settings/dashboard-access');
    $('#allowWorkstations').checked = policy.allow_workstations;
    $('#settingsDialog').showModal();
  }));
  $('#closeSettings').addEventListener('click', () => $('#settingsDialog').close());
  $('#cancelSettings').addEventListener('click', () => $('#settingsDialog').close());
  $('#settingsForm').addEventListener('submit', event => {
    event.preventDefault();
    act(async () => {
      const policy = await request('/settings/dashboard-access', { method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ allow_workstations: $('#allowWorkstations').checked }) });
      $('#settingsDialog').close();
      if (!policy.allow_workstations && !policy.current_client_can_access_when_disabled) {
        dashboardBlocked = true;
        const message = el('main', 'access-blocked');
        message.append(el('h1', '', 'Dashboard đã tắt truy cập từ máy trạm'),
          el('p', '', 'Mở Dashboard trên Server hoặc từ IP quản trị đã cấu hình để thay đổi cài đặt.'));
        document.body.replaceChildren(message);
      } else notice('Đã lưu cài đặt Dashboard.', true);
    });
  });
  document.querySelectorAll('.nav-item').forEach(nav => nav.addEventListener('click', () => showTab(nav.dataset.tab)));
  $('#search').addEventListener('input', renderDevices);
  $('#filter').addEventListener('change', renderDevices);
  $('#detailShade').addEventListener('click', closeDetail);
  document.addEventListener('keydown', event => { if (event.key === 'Escape') closeDetail(); });
  $('#refreshButton').addEventListener('click', () => act(async () => {
    await refreshDevices();
    if (state.tab === 'files') await loadFileBrowsers();
    if (state.tab === 'updates') await loadUpdates();
    if (state.tab === 'remote') await loadRemote();
  }, 'Đã làm mới dữ liệu.'));
  $('#fileDevice').addEventListener('change', () => {
    fileState.receive.path = ''; fileState.receive.selected = null;
    fileState.dest.path = '';
    updateFileActions();
    act(() => Promise.all([loadExplorer('receive', ''), loadExplorer('dest', '')]));
  });
  $('#openServerPicker').addEventListener('click', openServerPicker);
  $('#serverUp').addEventListener('click', () => loadServerPicker(parentPath(pickerState.path, true)));
  $('#closeServerPicker').addEventListener('click', () => $('#serverPicker').close());
  $('#cancelServerPicker').addEventListener('click', () => $('#serverPicker').close());
  $('#confirmServerPicker').addEventListener('click', () => {
    if (!pickerState.selected) return;
    fileState.server.selected = pickerState.selected;
    updateFileActions();
    $('#serverPicker').close();
  });
  $('#serverPicker').addEventListener('close', () => {
    ++pickerState.seq;
    $('#openServerPicker').focus();
  });
  for (const which of ['receive', 'dest']) {
    $(`#${which}Up`).addEventListener('click', () => act(() => loadExplorer(which,
      parentPath(fileState[which].path, which !== 'server'))));
  }
  $('#receiveAction').addEventListener('click', () => act(async () => {
    const selected = fileState.receive.selected;
    if (selected?.kind !== 'file') return;
    await request('/transfers/receive', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_id: Number($('#fileDevice').value), path: selected.path, kind: selected.kind }) });
  }, 'Đã yêu cầu nhận. File sẽ xuất hiện trong Downloads/device tương ứng trên Server.'));
  $('#sendAction').addEventListener('click', () => act(async () => {
    const selected = fileState.server.selected;
    if (!selected || !fileState.dest.path) return;
    await request('/transfers/send-from-server', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_id: Number($('#fileDevice').value), source_path: selected.path,
        destination_dir: fileState.dest.path }) });
  }, 'Đã yêu cầu gửi file đến thư mục đã chọn.'));
  $('#refreshUpdates').addEventListener('click', () => act(loadUpdates));
  $('#publishLocal').addEventListener('click', () => act(async () => {
    const result = await request('/releases/publish-local', { method: 'POST' });
    await refreshDevices(); await loadUpdates();
    notice(`Đã phát hành v${result.version}. Máy online sẽ cập nhật ở lần kiểm tra kế tiếp; máy offline cập nhật khi kết nối lại.`, true);
  }));
  $('#remoteSearch').addEventListener('input', renderRemoteCards);
  $('#endRemote').addEventListener('click', () => act(async () => {
    if (!state.remoteSession) return;
    await request(`/remote-sessions/${encodeURIComponent(state.remoteSession)}/end`, { method: 'POST' });
    state.remoteSession = null;
    await loadRemote();
    notice('Đã kết thúc phiên Remote.', true);
  }));
}
function clock() { $('#localTime').textContent = new Date().toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' }); }
window.addEventListener('message', event => {
  if (event.origin === location.origin && event.source === $('#remoteFrame').contentWindow &&
      event.data?.type === 'factorymonitor-remote-error' && typeof event.data.message === 'string')
    notice(event.data.message);
});
bind(); clock(); setInterval(clock, 30000);
act(refreshDevices);
setInterval(() => { if (!document.hidden && !dashboardBlocked) act(async () => {
  await refreshDevices();
  if (!$('#timeSyncPanel').hidden) await loadTimeSync();
  if (state.tab === 'updates') await loadUpdates();
  if (state.tab === 'remote') await loadRemote();
}); }, 10000);
