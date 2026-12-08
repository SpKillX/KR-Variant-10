/* Клиент показывает только данные своего сервера; репликацией занимается backend. */
const $ = (id) => document.getElementById(id);
const labels = {todo: 'Запланировано', doing: 'В работе', done: 'Готово'};
let state, boardKey = '', selectedId, loading = false;

function element(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function error(message) {
  $('error').textContent = message || '';
  $('error').hidden = !message;
}

async function request(path, body) {
  const response = await fetch(path, body === undefined ? {cache: 'no-store'} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  });
  const data = await response.json();
  if (response.status === 401) {
    document.body.classList.add('signed-out');
    if ($('signin')) $('signin').hidden = false;
    if ($('add-user')) $('add-user').hidden = true;
    if ($('audit-panel')) $('audit-panel').hidden = true;
    if ($('signout')) $('signout').hidden = true;
  }
  if (!response.ok) throw new Error(data.error || `Ошибка HTTP ${response.status}`);
  return data;
}

async function action(path, body) {
  try {
    await request(path, body);
    error('');
    await refresh();
    return true;
  } catch (err) {
    error(`Изменение не подтверждено сервером. ${err.message}. Проверьте доску перед повтором.`);
    return false;
  }
}

function button(text, callback, className) {
  const btn = element('button', text, className);
  btn.type = 'button';
  btn.onclick = async () => {
    btn.disabled = true;
    try { await callback(); } finally { btn.disabled = false; }
  };
  return btn;
}

function renderBoard() {
  if (boardKey === state.hash) return;
  // Не заменяем select под клавиатурным фокусом во время фонового опроса.
  if ($('board').contains(document.activeElement) && document.activeElement.tagName === 'SELECT') return;
  boardKey = state.hash;
  for (const status of Object.keys(labels)) {
    const tasks = state.tasks.filter(task => task.status === status);
    $(status).replaceChildren();
    $(`count-${status}`).textContent = tasks.length;
    if (!tasks.length) $(status).append(element('p', 'Здесь пока нет задач', 'empty'));
    for (const task of tasks) {
      const card = element('article', undefined, 'card');
      card.append(element('h4', task.title));
      const select = element('select');
      select.setAttribute('aria-label', `Статус: ${task.title}`);
      for (const [value, label] of Object.entries(labels)) {
        const option = element('option', label);
        option.value = value;
        option.selected = task.status === value;
        select.append(option);
      }
      select.onchange = async () => {
        const value = select.value;
        select.blur();
        const ok = await action('/api/tasks', {action: 'edit', id: task.id, status: value});
        if (!ok) select.value = task.status;
      };
      card.append(select);
      const actions = element('div', undefined, 'card-actions');
      actions.append(button(`+1 · ${task.votes}`, async () => {
        document.activeElement.blur();
        await action('/api/tasks', {action: 'vote', id: task.id});
      }, 'vote'));
      actions.append(button('Название', () => {
        selectedId = task.id;
        $('edit-title').value = task.title;
        $('edit-dialog').showModal();
      }));
      actions.append(button('Удалить', () => {
        selectedId = task.id;
        $('delete-dialog').showModal();
      }));
      card.append(actions, element('div', `Версия названия: ${task.versions.title.join(' / ')}`, 'version'));
      $(status).append(card);
    }
  }
  $('count').textContent = `Задач: ${state.tasks.length}`;
}

async function refresh() {
  if (loading) return;
  loading = true;
  try {
    state = await request('/api/state');
    $('node').textContent = state.node;
    $('connection').textContent = state.online ? 'Синхронизация включена. Состояние связей — ниже.' : 'Узел изолирован. Локальные изменения продолжают сохраняться.';
    $('indicator').classList.toggle('offline', !state.online);
    $('network').disabled = false;
    $('network').textContent = state.online ? 'Отключить синхронизацию' : 'Восстановить синхронизацию';
    $('sync').disabled = !state.online;
    $('hash').textContent = state.hash;
    $('clock').textContent = state.clock;
    $('deleted').textContent = state.tombstones;
    if (!$('nodes').children.length) {
      const here = element('a', `Узел ${state.node} · текущий`, 'active');
      here.href = '/';
      $('nodes').append(here);
      for (const peer of Object.keys(state.peers)) {
        const link = element('a', `Реплика · ${new URL(peer).port} ↗`);
        link.href = peer;
        link.target = '_blank';
        link.rel = 'noopener';
        $('nodes').append(link);
      }
    }
    $('peers').replaceChildren();
    for (const [peer, link] of Object.entries(state.peers)) {
      const status = !state.online ? 'обмен отключён' : link.ok ? 'последний обмен успешен' : 'нет подтверждённого обмена';
      $('peers').append(element('div', `${new URL(peer).port} · ${status}`, 'peer'));
    }
    renderBoard();
    if (window.renderDocuments) window.renderDocuments();
  } catch (err) {
    $('connection').textContent = 'Сервер недоступен. Данные на экране могут быть устаревшими.';
    $('network').disabled = true;
    $('sync').disabled = true;
    $('indicator').classList.add('offline');
  } finally { loading = false; }
}

$('create').onsubmit = async (event) => {
  event.preventDefault();
  const title = $('title').value.trim();
  if (!title) return error('Введите непустое название задачи.');
  const submit = event.submitter;
  submit.disabled = true;
  if (await action('/api/tasks', {action: 'create', title})) $('title').value = '';
  submit.disabled = false;
};
$('network').onclick = () => action('/api/network', {online: !state.online});
$('sync').onclick = () => action('/api/sync', {});
$('cancel-edit').onclick = () => $('edit-dialog').close();
$('cancel-delete').onclick = () => $('delete-dialog').close();
$('edit-form').onsubmit = async (event) => {
  event.preventDefault();
  const title = $('edit-title').value.trim();
  if (!title) return;
  event.submitter.disabled = true;
  if (await action('/api/tasks', {action: 'edit', id: selectedId, title})) $('edit-dialog').close();
  event.submitter.disabled = false;
};
$('delete-form').onsubmit = async (event) => {
  event.preventDefault();
  event.submitter.disabled = true;
  if (await action('/api/tasks', {action: 'delete', id: selectedId})) $('delete-dialog').close();
  event.submitter.disabled = false;
};
refresh();
setInterval(refresh, 1000);
