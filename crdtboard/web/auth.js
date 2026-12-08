const account = document.createElement('section');
account.className = 'summary';
account.innerHTML = `<h2>Аккаунт узла</h2><p id="identity">Войдите для доступа к данным.</p><form id="signin"><label>Логин <input name="name" required autocomplete="username"></label><label>Пароль <input name="password" type="password" required autocomplete="current-password"></label><button>Войти</button></form><button id="signout" hidden>Выйти</button><form id="add-user" hidden><h3>Создать аккаунт на этом узле</h3><input name="name" placeholder="Логин" required pattern="[A-Za-z0-9_-]{3,40}"><input name="password" type="password" placeholder="Пароль от 10 символов" required minlength="10" autocomplete="new-password"><select name="role"><option value="reader">Читатель</option><option value="editor">Редактор</option><option value="admin">Администратор</option></select><button>Создать</button></form><p id="account-message" role="status"></p><details id="audit-panel" hidden><summary>Авторы последних изменений этого узла</summary><button id="load-audit">Обновить журнал</button><pre id="audit-text"></pre></details>`;
document.querySelector('main').prepend(account);
async function authState() {
  try {
    const me = await request('/api/me');
    document.body.classList.remove('signed-out');
    document.body.classList.toggle('reader', me.role === 'reader');
    $('identity').textContent = `${me.name} · ${me.role}`;
    $('signin').hidden = true; $('signout').hidden = false;
    $('add-user').hidden = me.role !== 'admin'; $('audit-panel').hidden = false;
    await refresh();
  } catch { $('identity').textContent = 'Требуется вход в аккаунт этого узла.'; }
}
for (const [id,path] of [['signin','/api/login'],['add-user','/api/users']]) {
  $(id).onsubmit = async e => {
    e.preventDefault(); e.submitter.disabled = true;
    try { await request(path,Object.fromEntries(new FormData(e.target))); e.target.reset(); $('account-message').textContent='Готово'; await authState(); }
    catch(err) { $('account-message').textContent=err.message; }
    finally { e.submitter.disabled=false; }
  };
}
$('signout').onclick = async () => { await request('/api/logout',{}); location.reload(); };
$('load-audit').onclick = async () => {
  try { const rows=await request('/api/audit'); $('audit-text').textContent=rows.map(r=>`${new Date(r.at*1000).toLocaleString()} · ${r.author} · ${r.action} · ${r.id}`).join('\n') || 'Нет записей'; }
  catch(err) { $('account-message').textContent=err.message; }
};
authState();
document.body.classList.add('signed-out');
