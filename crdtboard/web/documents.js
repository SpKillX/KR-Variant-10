let editingDocument = null, editorParents = [], editorKind = 'document', editorBaseline = '', docsKey = '', pendingDocumentDelete;
const draftValue = () => JSON.stringify([$('doc-title').value, $('doc-text').value]);
const dirtyDocument = () => $('document-editor').open && draftValue() !== editorBaseline;

const documentFilter = element('select');
documentFilter.id = 'doc-filter';
documentFilter.setAttribute('aria-label', 'Фильтр документов');
for (const [value, label] of [['all', 'Все тексты'], ['note', 'Заметки'], ['document', 'Документы'], ['conflicts', 'С конфликтами']]) {
  const option = element('option', label);
  option.value = value;
  documentFilter.append(option);
}
$('doc-search').after(documentFilter);
documentFilter.onchange = () => { if (state) window.renderDocuments(); };

function closeDocument() {
  if ($('save-document').disabled) return;
  if (dirtyDocument() && !window.confirm('Закрыть без сохранения изменений?')) return;
  $('document-editor').close();
}

function openDocument(doc = null, kind = 'document') {
  editingDocument = doc?.id || null;
  editorKind = doc?.kind || kind;
  editorParents = doc ? [...doc.heads] : [];
  const revisions = doc ? Object.entries(doc.revisions).sort((a,b) => b[1].stamp[0] - a[1].stamp[0] || b[1].stamp[1].localeCompare(a[1].stamp[1])) : [];
  const current = revisions.find(([id]) => doc.heads.includes(id))?.[1];
  $('editor-heading').textContent = editorKind === 'note' ? 'Заметка' : 'Текстовый документ';
  $('doc-title').value = current?.title || '';
  $('doc-text').value = current?.text || '';
  editorBaseline = draftValue();
  $('doc-feedback').textContent = '';
  $('doc-notice').textContent = editorParents.length > 1 ? `Есть ${editorParents.length} конкурирующие версии. Сравните их в истории и сохраните согласованный текст.` : 'Сохранение вручную. Чужие изменения не заменят ваш черновик.';
  $('doc-history').replaceChildren();
  for (const [id, rev] of revisions) {
    const item = element('details');
    item.append(element('summary', `${doc.heads.includes(id) ? 'Текущая ветка' : 'История'} · ${rev.stamp.join(' / ')} · ${rev.title}`));
    item.append(element('pre', rev.text || '(Пустой текст)'));
    item.append(button('Взять за основу', () => {
      if ($('save-document').disabled) return;
      if (dirtyDocument() && !window.confirm('Заменить несохранённый текст выбранной версией?')) return;
      $('doc-title').value = rev.title;
      $('doc-text').value = rev.text;
      updateDocumentLength();
    }, 'secondary'));
    $('doc-history').append(item);
  }
  if (!revisions.length) $('doc-history').append(element('p', 'После первого сохранения здесь появятся версии.'));
  updateDocumentLength();
  $('document-editor').showModal();
}

function updateDocumentLength() {
  $('doc-length').textContent = `${$('doc-text').value.length} / 20 000 символов`;
}

window.renderDocuments = function() {
  const docs = state.documents || [];
  if ($('document-editor').open && editingDocument) {
    const current = docs.find(d => d.id === editingDocument);
    if (!current) $('doc-notice').textContent = 'Документ удалён на другом узле. Черновик можно скачать в .txt.';
    else if (JSON.stringify(current.heads) !== JSON.stringify(editorParents)) {
      $('doc-notice').textContent = 'На сервере появились другие версии. Ваш черновик сохранён в редакторе. Сохранение создаст отдельную ветку; затем откройте документ заново для объединения.';
    }
  }
  const query = $('doc-search').value.trim().toLocaleLowerCase();
  const filter = documentFilter.value;
  const key = JSON.stringify([state.hash, query, filter]);
  if (key === docsKey) return;
  docsKey = key;
  $('document-list').replaceChildren();
  for (const doc of docs) {
    if (filter === 'conflicts' && doc.heads.length < 2) continue;
    if (filter !== 'all' && filter !== 'conflicts' && doc.kind !== filter) continue;
    const current = doc.heads.map(id => doc.revisions[id]);
    if (query && !current.some(r => `${r.title}\n${r.text}`.toLocaleLowerCase().includes(query))) continue;
    const rev = [...current].sort((a,b) => b.stamp[0] - a.stamp[0] || b.stamp[1].localeCompare(a.stamp[1]))[0];
    const card = element('article', undefined, 'card document-card');
    card.append(element('p', doc.kind === 'note' ? 'ЗАМЕТКА' : 'ДОКУМЕНТ', 'eyebrow'), element('h4', rev.title));
    card.append(element('p', rev.text.slice(0,160) || 'Пустой документ', 'document-excerpt'));
    card.append(element('p', doc.heads.length > 1 ? `Конфликт: ${doc.heads.length} версии — требуется объединение` : `Сохранено версий: ${Object.keys(doc.revisions).length}`, doc.heads.length > 1 ? 'conflict' : 'version'));
    const actions = element('div', undefined, 'card-actions');
    actions.append(button('Открыть', () => openDocument(doc)));
    actions.append(button('Удалить', () => {
      pendingDocumentDelete = doc.id;
      $('delete-document-dialog').showModal();
    }));
    card.append(actions);
    $('document-list').append(card);
  }
  if (!$('document-list').children.length) $('document-list').append(element('p', query || filter !== 'all' ? 'Нет текстов, соответствующих поиску и фильтру.' : 'Создайте первую заметку или документ для команды.', 'empty'));
};
$('new-note').onclick = () => openDocument(null, 'note');
$('new-document').onclick = () => openDocument(null, 'document');
$('doc-search').oninput = () => { if (state) window.renderDocuments(); };
$('doc-text').oninput = updateDocumentLength;
$('close-document').onclick = closeDocument;
$('document-editor').addEventListener('cancel', event => { event.preventDefault(); closeDocument(); });
$('document-editor').addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && !event.altKey && event.code === 'KeyS') {
    event.preventDefault();
    if (!$('save-document').disabled && !event.repeat) $('document-form').requestSubmit();
  }
});
$('save-document').title = 'Сохранить (Ctrl+S / ⌘S)';
const saveHint = element('p', 'Сохранить: Ctrl+S (⌘S на macOS).', 'version');
$('doc-length').after(saveHint);
window.addEventListener('beforeunload', event => { if (dirtyDocument()) {event.preventDefault(); event.returnValue = '';} });
$('document-form').onsubmit = async event => {
  event.preventDefault();
  if ($('save-document').disabled) return;
  const title = $('doc-title').value.trim(), text = $('doc-text').value;
  if (!title) { $('doc-feedback').textContent = 'Введите непустое название.'; return; }
  const body = editingDocument ? {action:'save', id:editingDocument, title, text, parents:editorParents} : {action:'create', kind:editorKind, title, text};
  $('save-document').disabled = true;
  $('close-document').disabled = true;
  $('doc-title').disabled = true;
  $('doc-text').disabled = true;
  try {
    await request('/api/documents', body);
    editorBaseline = draftValue();
    $('document-editor').close();
    await refresh();
  } catch (err) {
    $('doc-feedback').textContent = `Сохранение не подтверждено: ${err.message}. Черновик оставлен в редакторе. Проверьте версии перед повтором.`;
  } finally {
    $('save-document').disabled = false;
    $('close-document').disabled = false;
    $('doc-title').disabled = false;
    $('doc-text').disabled = false;
  }
};
$('export-document').onclick = () => {
  const blob = new Blob([$('doc-text').value], {type:'text/plain;charset=utf-8'});
  const url = URL.createObjectURL(blob), link = element('a');
  link.href = url;
  link.download = ($('doc-title').value.trim().replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').slice(0,100) || 'document') + '.txt';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
$('cancel-delete-document').onclick = () => $('delete-document-dialog').close();
$('confirm-delete-document').onclick = async () => {
  $('confirm-delete-document').disabled = true;
  const ok = await action('/api/documents', {action:'delete', id:pendingDocumentDelete});
  $('confirm-delete-document').disabled = false;
  $('delete-document-dialog').close();
  if (!ok) error('Не удалось подтвердить удаление документа. Проверьте соединение.');
};
if (state) window.renderDocuments();
