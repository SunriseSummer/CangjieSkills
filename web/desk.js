import { el, inline } from './reader.js';

// Keep unsaved text in its own tab. Revision and content checks also protect
// against a different edition replacing a database at the same path.
export function draftBook(workspace, version) {
  const prefix = 'cangjie-skills:draft:' + version + ':' + workspace + ':';
  const records = new Map();
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (!key.startsWith(prefix)) continue;
      let note;
      try { note = JSON.parse(sessionStorage.getItem(key)); } catch { continue; }
      if (note && prefix + note.id === key && Number.isInteger(note.revision)
          && ['id', 'title', 'summary', 'body', 'reason', 'base'].every(k => typeof note[k] === 'string')) {
        records.set(note.id, note);
      }
    }
  } catch { /* In-memory recovery still works until the tab reloads. */ }
  return {
    get: id => records.get(id),
    ids: () => [...records.keys()],
    put(note) {
      records.set(note.id, note);
      try {
        sessionStorage.setItem(prefix + note.id, JSON.stringify(note));
        return true;
      } catch { return false; }
    },
    remove(id) {
      records.delete(id);
      try { sessionStorage.removeItem(prefix + id); } catch { /* Storage unavailable. */ }
    },
  };
}

function control(text, action, cls = 'flat') {
  const button = el('button', cls, text);
  button.type = 'button';
  button.onclick = action;
  return button;
}

function selector(label, choices, selected) {
  const select = el('select');
  select.setAttribute('aria-label', label);
  for (const [value, text] of choices) select.append(new Option(text, value));
  select.value = selected;
  return select;
}

function record(item, open, caption) {
  const button = control('', () => open(item.id), 'result');
  const header = el('span', 'result-head');
  header.append(el('b', '', item.title));
  if (item.availability === 'quarantined') header.append(el('span', 'isolated', '已隔离'));
  if (caption) header.append(el('small', '', caption));
  button.append(header, el('span', 'ref-id', item.id));
  return button;
}

export function tryQuery(panel, api, open, initial, domain, domains) {
  const form = el('form', 'trial');
  const input = el('input');
  input.type = 'search';
  input.placeholder = '输入一个符号、任务或诊断';
  input.setAttribute('aria-label', '试查问题');
  input.value = initial.slice(0, 240);
  input.maxLength = 240;
  input.required = true;
  const submit = el('button', 'primary', '试查');
  const choices = Object.entries(domains)
    .filter(([key]) => key !== 'index').map(([key, [name]]) => [key, name]);
  const scope = selector('试查范围', [['', '所有分类'], ...choices], domain);
  const strategy = selector('检索策略', [['hybrid', '混合检索'], ['baseline', 'BM25 对照']], 'hybrid');
  const result = el('section', 'trial-result');
  result.setAttribute('aria-live', 'polite');
  form.append(input, submit, scope, strategy);
  panel.append(form, el('p', 'hint', '查询当前数据库中已保存的内容。最多列出五项，分数仅用于同次查询的排序。'), result);
  input.focus();
  input.select();

  let token = 0;
  function reset() {
    token++;
    submit.disabled = false;
    result.replaceChildren();
  }
  input.oninput = scope.onchange = strategy.onchange = reset;
  form.onsubmit = async event => {
    event.preventDefault();
    const query = input.value.trim();
    if (!query) return input.focus();
    const request = ++token;
    submit.disabled = true;
    result.replaceChildren(el('p', 'hint', '正在检索…'));
    try {
      const hits = await api('search', {}, { query, domain: scope.value, strategy: strategy.value });
      if (request !== token) return;
      result.replaceChildren();
      if (!hits.length) result.append(el('p', 'empty', '未找到可靠候选。请检查范围，或补充类型名和操作。'));
      for (const [i, hit] of hits.entries()) {
        const row = record(hit, open, '#' + (i + 1) + ' · ' + hit.score);
        const summary = el('span', 'result-summary');
        inline(summary, hit.summary || '');
        // Results are a single navigation target. Avoid nested navigation controls.
        for (const link of summary.querySelectorAll('button')) link.replaceWith(link.textContent);
        row.append(summary);
        if (hit.availability !== 'quarantined') {
          for (const signature of hit.signatures?.length ? hit.signatures : [hit.signature]) {
            if (signature) row.append(el('code', 'sig', signature));
          }
        }
        if (hit.evidence?.length) row.append(el('span', 'signals', hit.evidence.join(' · ')));
        result.append(row);
      }
    } catch (e) {
      if (request === token) result.replaceChildren(el('p', 'warn', e.message));
    } finally {
      if (request === token) submit.disabled = false;
    }
  };
}

export async function showReferences(panel, api, open, item, kinds) {
  const loading = el('p', 'hint', '正在核对引用…');
  panel.append(el('strong', '', item.title), loading);
  try {
    const { incoming, outgoing, unresolved, revision } = await api('references', { id: item.id });
    loading.remove();
    if (revision !== item.revision) panel.append(el('p', 'warn', '此条目已有更新，引用结果来自最新版本。请刷新后再编辑。'));
    if (unresolved.length) panel.append(el('p', 'warn', '找不到以下目标　' + unresolved.join('、')));
    const tabs = el('div', 'tabs');
    const rows = el('div');
    const filter = el('input');
    filter.type = 'search';
    filter.placeholder = '按标题或 ID 筛选引用';
    filter.setAttribute('aria-label', filter.placeholder);
    let active;
    function display() {
      const q = filter.value.trim().toLowerCase();
      const entries = active.filter(r => !q || (r.title + ' ' + r.id).toLowerCase().includes(q));
      rows.replaceChildren(...entries.map(r => record(r, open, kinds[r.kind])));
      if (!entries.length) rows.append(el('p', 'empty', q ? '没有匹配的条目。' : '暂无此类引用。'));
    }
    for (const [title, records] of [['引用此条目', incoming], ['此条目引用', outgoing]]) {
      const tab = control(title + ' · ' + records.length, () => {
        active = records;
        for (const entry of tabs.children) entry.setAttribute('aria-pressed', entry === tab);
        display();
      });
      tabs.append(tab);
    }
    filter.oninput = display;
    panel.append(tabs, filter, rows);
    (incoming.length ? tabs.firstChild : tabs.lastChild).click();
  } catch (e) {
    loading.replaceWith(el('p', 'warn', e.message));
  }
}
