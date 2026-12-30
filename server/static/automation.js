let selectedTask = null;
let editingTask = null;
let selectedDefinition = null;
let taskSignature = '';
let savedAppPaths = [];
const autoLabels = {queued:'Chờ máy trạm nhận lệnh', running:'Đã nhận lệnh', closing:'Đang đóng', opening:'Đang mở', waiting:'Chờ cửa sổ', success:'Thành công', failed:'Thất bại'};
const stepLabels = {open:'Mở ứng dụng', close:'Đóng ứng dụng', wait:'Chờ cửa sổ'};

function postAuto(path, data) {
  return request(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
}

function showAutoPanel(panel) {
  for (const id of ['autoForm','autoDetail','autoTargets','autoEmpty']) $('#'+id).hidden = id !== panel;
}

function taskSteps(task) {
  if (task.steps) return task.steps;
  if (task.action?.startsWith('[')) return JSON.parse(task.action);
  return [{op:'close',app:'MAIN_APP'}, {op:'open',app:task.action === 'update' ? 'UPDATE_APP' : 'MAIN_APP'}, {op:'wait',app:'MAIN_APP',title:''}];
}

function selectAutoTask(task) {
  selectedTask = task.id;
  selectedDefinition = task;
  $('#autoDetailName').textContent = task.name;
  $('#autoDetailSteps').replaceChildren(...taskSteps(task).map(step => {
    const row = el('li','auto-detail-step');
    row.append(el('strong','',stepLabels[step.op] || step.op), el('span','',step.app + (step.title ? ' · '+step.title : '')));
    return row;
  }));
  showAutoPanel('autoDetail');
  taskSignature = '';
  act(loadAutomation);
}

function chooseAutoTargets() {
  if (!selectedDefinition) return;
  $('#targetName').textContent = selectedDefinition.name;
  $('#autoTargets fieldset div').replaceChildren(...state.devices.map(device => {
    const label = el('label','auto-device');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = device.id;
    label.append(box, el('span','',device.name));
    return label;
  }));
  showAutoPanel('autoTargets');
}

function openAutoEditor(task = null) {
  editingTask = task?.id ?? null;
  $('#autoFormTitle').textContent = task ? 'Sửa tính năng' : 'Tạo tính năng';
  $('#autoForm').elements.name.value = task?.name || '';
  $('#steps').replaceChildren();
  if (task) taskSteps(task).forEach(addCaseStep);
  else addCaseStep();
  showAutoPanel('autoForm');
}

async function loadAutomation() {
  const data = await request('/automation');
  savedAppPaths = [...new Set(data.tasks.flatMap(task => taskSteps(task).map(step => step.app)).filter(path => path.startsWith('/')))];
  const signature = JSON.stringify([data.tasks, selectedTask]);
  if (signature !== taskSignature) {
    taskSignature = signature;
    $('#autoCount').textContent = data.tasks.length;
    $('#autoTasks').replaceChildren(...data.tasks.map(task => {
      const card = button('', 'auto-task'+(task.id === selectedTask ? ' selected' : ''), () => selectAutoTask(task));
      const icon = el('span','auto-task-icon','⇄');
      const info = el('span','auto-task-info');
      info.append(el('strong','',task.name), el('small','',taskSteps(task).length+' bước'));
      card.append(icon,info,el('span','auto-arrow','›'));
      return card;
    }));
  }
  const rows = data.runs.map(run => {
    const row = el('div','auto-run');
    const name = el('div','auto-run-name');
    name.append(el('strong','',deviceName(run.device)),el('small','',run.name));
    row.append(name,el('span','auto-run-detail',run.detail || '—'),el('span','auto-badge '+run.state,autoLabels[run.state] || run.state));
    return row;
  });
  $('#autoRuns').replaceChildren(...(rows.length ? rows : [el('p','auto-no-runs','Chưa có lượt chạy nào.')]));
}

$('#autoAdd').onclick = () => { selectedTask = null; selectedDefinition = null; taskSignature = ''; openAutoEditor(); act(loadAutomation); };
$('#autoCancel').onclick = () => { showAutoPanel(selectedDefinition ? 'autoDetail' : 'autoEmpty'); };
$('#targetCancel').onclick = () => showAutoPanel('autoDetail');
$('#autoEdit').onclick = () => openAutoEditor(selectedDefinition);
$('#autoRun').onclick = chooseAutoTargets;

function autoIcon(name) {
  const paths = {
    up: '<path d="m6 14 6-6 6 6"/>',
    down: '<path d="m6 10 6 6 6-6"/>',
    remove: '<path d="m7 7 10 10M17 7 7 17"/>',
    chevron: '<path d="m6 9 6 6 6-6"/>'
  };
  const icon = document.createElementNS('http://www.w3.org/2000/svg','svg');
  icon.setAttribute('viewBox','0 0 24 24');
  icon.setAttribute('fill','none');
  icon.setAttribute('stroke','currentColor');
  icon.setAttribute('stroke-width','1.8');
  icon.setAttribute('stroke-linecap','round');
  icon.setAttribute('stroke-linejoin','round');
  icon.setAttribute('aria-hidden','true');
  icon.innerHTML = paths[name];
  return icon;
}

function autoIconButton(name, label, click) {
  const control = button('', 'auto-icon-button', click);
  control.title = label;
  control.setAttribute('aria-label', label);
  control.append(autoIcon(name));
  return control;
}

function addCaseStep(step = {}) {
  const row = el('li','auto-step');
  const op = el('select','auto-op');
  op.setAttribute('aria-label','Hành động');
  for (const [value,label] of Object.entries(stepLabels)) op.add(new Option(label,value));
  const picker = el('div','auto-path-picker');
  const app = el('input','auto-app');
  app.value = step.app || '';
  app.required = true;
  app.placeholder = '/home/user/Desktop/App.desktop';
  app.setAttribute('aria-label','Đường dẫn file ứng dụng');
  app.setAttribute('autocomplete','off');
  const menu = el('div','auto-path-menu');
  menu.hidden = true;
  const toggle = button('','auto-path-toggle',() => {
    if (menu.hidden) showPaths(); else menu.hidden = true;
  });
  toggle.append(autoIcon('chevron'));
  toggle.setAttribute('aria-label','Chọn đường dẫn đã dùng');
  function showPaths() {
    const paths = [...new Set([...savedAppPaths, ...[...document.querySelectorAll('#steps .auto-app')].map(input => input.value.trim())])]
      .filter(path => path.startsWith('/'));
    menu.replaceChildren(...paths.map(path => button(path,'auto-path-option',() => {
      app.value = path;
      menu.hidden = true;
      app.focus();
      menu.hidden = true;
    })));
    if (!paths.length) menu.append(el('div','auto-path-hint','Nhập đường dẫn file trên máy trạm'));
    menu.hidden = false;
  }
  app.addEventListener('input',() => { menu.hidden = true; });
  picker.addEventListener('focusout',event => {
    if (!picker.contains(event.relatedTarget)) menu.hidden = true;
  });
  picker.append(app,toggle,menu);
  const title = el('input','auto-title');
  title.placeholder = 'Tiêu đề cửa sổ';
  title.value = step.title || '';
  title.hidden = step.op !== 'wait';
  op.value = step.op || 'open';
  title.setAttribute('aria-label','Tiêu đề cửa sổ');
  op.onchange = () => { title.hidden = op.value !== 'wait'; };
  const controls = el('div','auto-step-controls');
  const up = autoIconButton('up','Đưa lên',() => { if(row.previousElementSibling) row.previousElementSibling.before(row); });
  const down = autoIconButton('down','Đưa xuống',() => { if(row.nextElementSibling) row.nextElementSibling.after(row); });
  const remove = autoIconButton('remove','Xóa bước',() => row.remove());
  up.title = 'Đưa lên'; down.title = 'Đưa xuống'; remove.title = 'Xóa bước';
  controls.append(up,down,remove);
  const heading = el('div','auto-step-header');
  heading.append(el('span','auto-step-number'), controls);
  const fields = el('div','auto-step-fields');
  const actionField = el('label','auto-step-field');
  const selectWrap = el('span','auto-select-wrap');
  selectWrap.append(op,autoIcon('chevron'));
  actionField.append(el('span','','Hành động'),selectWrap);
  const pathField = el('label','auto-step-field');
  pathField.append(el('span','','Đường dẫn ứng dụng'),picker);
  fields.append(actionField,pathField);
  const titleField = el('label','auto-step-field auto-title-field');
  titleField.append(el('span','','Tiêu đề cửa sổ'),title);
  titleField.hidden = title.hidden;
  op.onchange = () => { title.hidden = op.value !== 'wait'; titleField.hidden = title.hidden; };
  fields.append(titleField);
  row.append(heading,fields);
  $('#steps').append(row);
}

$('#addStep').onclick = addCaseStep;
addCaseStep();
$('#autoForm').onsubmit = event => {
  event.preventDefault();
  const form = event.target;
  act(async () => {
    const steps = [...$('#steps').children].map(row => {
      const op = row.querySelector('.auto-op');
      const app = row.querySelector('.auto-app');
      const title = row.querySelector('.auto-title');
      return {op:op.value, app:app.value.trim(), title:op.value === 'wait' ? title.value.trim() : ''};
    });
    if (steps.at(-1)?.op === 'open') throw new Error('Bước cuối cần đóng ứng dụng hoặc chờ cửa sổ để xác nhận thành công');
    const payload = {name:form.elements.name.value,steps};
    const result = editingTask === null ? await postAuto('/automation',payload)
      : await request('/automation/'+editingTask,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    selectedDefinition = {id:result.id,name:payload.name,steps};
    selectedTask = result.id;
    taskSignature = '';
    form.reset();
    $('#steps').replaceChildren();
    addCaseStep();
    selectAutoTask(selectedDefinition);
    await loadAutomation();
  });
};
$('#autoTargets').onsubmit = event => {
  event.preventDefault();
  const form = event.target;
  act(async () => {
    const devices = [...form.querySelectorAll('input:checked')].map(box => Number(box.value));
    if (!devices.length) throw new Error('Chọn ít nhất một máy trạm');
    await postAuto('/automation/'+selectedTask+'/run',{devices});
    showAutoPanel('autoDetail');
    await loadAutomation();
  });
};
setInterval(() => { if (state.tab === 'automation') act(loadAutomation); },3000);
