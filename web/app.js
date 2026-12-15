import { draftBook, showReferences, tryQuery } from './desk.js';
import { el, inline, renderBody } from './reader.js';

const $ = id => document.getElementById(id);
const icons = {
  terminal: 'M2 4h20v16H2zM6 9l3 3-3 3m6 0h5',
  menu: 'M3 6h18M3 12h18M3 18h18',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  star: 'm12 2 3.2 6.5 7.1 1-5.2 5 1.2 7-6.3-3.3-6.3 3.3 1.2-7-5.2-5 7.1-1z',
  history: 'M3 11a9 9 0 1 1 2.5 7M3 5v6h6m3-4v5l3 2',
  code: 'm7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',
  book: 'M12 6v15C9 18 5 18 2 19V4c3-1 7-1 10 2 3-3 7-3 10-2v15c-3-1-7-1-10 2',
  box: 'm12 2 9 5v10l-9 5-9-5V7zm0 20V12M3 7l9 5 9-5m-13-2.8 9 5',
  tool: 'M14 4a6 6 0 0 0-2 7l-9 8a2 2 0 0 0 3 3l8-9a6 6 0 0 0 7-7l-4 4-3-3 4-4a6 6 0 0 0-4 1',
  file: 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h6',
  folder: 'M2 5h8l2 3h10v11H2z',
  database: 'M4 6a8 3 0 1 0 16 0A8 3 0 1 0 4 6v12a8 3 0 1 0 16 0V6M4 12a8 3 0 1 0 16 0',
  help: 'M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3q-1 .5-1 2m0 3v.1',
  search: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0m-2 6 5 5',
  x: 'm6 6 12 12M6 18 18 6',
  left: 'm15 5-7 7 7 7',
  right: 'm9 5 7 7-7 7',
  filter: 'M3 7h3m6 0h9M3 17h9m6 0h3M6 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0m6 10a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  edit: 'M4 15 16 3q1-1 2 0l3 3q1 1 0 2L9 20l-6 1zM14 5l5 5m-6 11h8',
  check: 'm4 12 5 5L20 6',
  copy: 'M8 8h13v13H8zM4 16H3V3h13v1',
  link: 'm9 15 6-6m-5-3 2-2a6 6 0 0 1 8 8l-2 2M6 10l-2 2a6 6 0 0 0 8 8l2-2',
};

function fillIcons(root = document) {
  for (const holder of root.querySelectorAll('[data-i]')) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', icons[holder.dataset.i]);
    svg.append(path);
    holder.prepend(svg);
    delete holder.dataset.i;
  }
}
function icon(name) {
  const i = el('i');
  i.dataset.i = name;
  return i;
}
function button(label, cls, action) {
  const b = el('button', cls, label);
  b.type = 'button';
  b.onclick = action;
  return b;
}

const modes = { all: ['全部条目', 'grid'], modified: ['最近修改', 'history'], starred: ['我的收藏', 'star'], drafts: ['本页草稿', 'edit'] };
const domains = {
  language: ['语言特性', 'code'], std: ['标准库', 'book'], stdx: ['扩展标准库', 'box'],
  tools: ['工具链', 'tool'], examples: ['应用示例', 'file'], index: ['综合索引', 'folder'],
};
const kinds = {
  'guide-leaf': '知识点', 'guide-index': '章节索引', 'guide-topic': '专题',
  'api-member': 'API 成员', 'api-member-index': '成员索引', 'api-type': '类型',
  'api-package': '包', 'api-extension': '扩展', 'example-leaf': '示例',
  'example-category': '示例分类', index: '索引',
};
const labels = { title: '标题', summary: '摘要', body: '正文' };
let savedKey, drafts;
const fmt = n => n.toLocaleString('zh-CN');
const initialId = new URLSearchParams(location.search).get('id');
let data = [], area = 'all', page = 1, doc = null, scope = null, editing = false;
let listRequest = 0, detailRequest = 0, diffRequest = 0, timer, toastTimer;
let favorites = new Set();
function prepareWorkspace({ workspace, version, stdx }) {
  $('edition').textContent = version;
  $('edition').title = 'stdx ' + stdx;
  savedKey = 'cangjie-skills-favorites:' + version;
  drafts = draftBook(workspace, version);
  try {
    const saved = JSON.parse(localStorage.getItem(savedKey));
    if (Array.isArray(saved)) favorites = new Set(saved.filter(x => typeof x === 'string').slice(0, 100));
  } catch { /* Bookmarks remain available in memory when storage is disabled. */ }
}

function notify(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3800);
}
async function api(route, params = {}, payload) {
  const res = await fetch('/api/' + route + '?' + new URLSearchParams(params), payload && {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Cangjie-Editor': '1' },
    body: JSON.stringify(payload),
  });
  const result = await res.json();
  if (!res.ok) throw Object.assign(new Error(result.error || '请求失败'), { status: res.status });
  return result;
}
function navigation() {
  $('status').textContent = '本地连接';
  const counts = { all: 0, modified: 0, starred: favorites.size, drafts: drafts.ids().length };
  for (const row of data) {
    counts[row.domain] = (counts[row.domain] || 0) + row.amount;
    counts.all += row.amount;
    counts.modified += row.edited;
    domains[row.domain] ??= [row.domain, 'folder'];
  }
  for (const [group, choices] of [['modes', modes], ['domains', domains]]) {
    const nav = $(group);
    nav.replaceChildren();
    for (const [key, [label, symbol]] of Object.entries(choices)) {
      if (group === 'domains' && !counts[key]) continue;
      const item = button('', 'nav-link', () => {
        area = key;
        scope = null;
        $('search').value = $('kind').value = $('sort').value = $('review').value = '';
        filterPanel(false);
        drawer(false);
        navigation();
        loadList();
      });
      item.setAttribute('aria-pressed', key === area);
      item.append(icon(symbol), el('span', '', label), el('small', '', fmt(counts[key])));
      nav.append(item);
    }
    fillIcons(nav);
  }
  $('mode').textContent = (modes[area] || domains[area])[0];
  const selected = $('kind').value;
  const types = new Set(data.filter(d => modes[area] || area === d.domain).map(d => d.kind));
  $('kind').replaceChildren(new Option('全部类型', ''));
  for (const type of [...types].sort()) $('kind').append(new Option(kinds[type] || type, type));
  if (types.has(selected)) $('kind').value = selected;
}
function activeRow() {
  for (const row of $('items').querySelectorAll('[data-id]')) {
    row.setAttribute('aria-current', row.dataset.id === doc?.id);
  }
}
function rowFor(item) {
  const b = button('', 'row', () => openDoc({ id: item.id }));
  b.dataset.id = item.id;
  const top = el('span', 'row-top');
  top.append(el('span', 'domain ' + item.domain, domains[item.domain]?.[0] || item.domain));
  if (item.availability === 'quarantined') top.append(el('span', 'isolated', '已隔离'));
  if (drafts.get(item.id)) top.append(el('span', 'pending', '草稿'));
  if (favorites.has(item.id)) top.append(icon('star'));
  if (item.revision > 1) top.append(el('small', '', 'r' + item.revision));
  const name = el('strong', '', item.title);
  name.title = item.title;
  b.append(top, name, el('span', 'excerpt', item.summary.replaceAll('\x60', '')));
  return b;
}
async function loadList(p = 1, select = true) {
  const request = ++listRequest;
  clearTimeout(timer);
  const args = { page: p, q: $('search').value.trim(), kind: $('kind').value, sort: $('sort').value };
  args.review = $('review').value;
  $('filters').classList.toggle('applied', Boolean(args.review || args.kind || args.sort));
  if (area === 'drafts') args.ids = JSON.stringify(drafts.ids());
  if (area === 'modified') args.modified = '1';
  if (area === 'starred') args.ids = JSON.stringify([...favorites]);
  if (domains[area]) args.domain = area;
  if (scope) args.parent_id = scope.id;
  $('scope').hidden = !scope;
  if (scope) $('scope').replaceChildren(button(scope.title + '  ×', 'flat', () => {
    scope = null;
    loadList();
  }));
  if (select && !editing) document.body.classList.remove('reading');
  $('items').setAttribute('aria-busy', 'true');
  try {
    const { items, total, size, page: current } = await api('list', args);
    if (request !== listRequest) return;
    page = current;
    const pages = Math.ceil(total / size);
    $('count').textContent = fmt(total);
    $('range').textContent = total ? fmt((page - 1) * size + 1) + ' – ' + fmt(Math.min(page * size, total)) : '';
    $('pages').textContent = total ? page + ' / ' + pages : '0';
    $('prev').disabled = page <= 1;
    $('next').disabled = page >= pages;
    const list = $('items');
    const offset = select ? 0 : list.scrollTop;
    list.replaceChildren(...items.map(rowFor));
    fillIcons(list);
    list.scrollTop = offset;
    if (!items.length) {
      const note = area === 'drafts' && !drafts.ids().length ? '尚无草稿。草稿仅保存在当前标签页中。' :
        area === 'starred' && !favorites.size ? '点击星标收藏常用条目。' :
        area === 'modified' && !args.q ? '没有符合条件的修订。' : '没有匹配项，请缩短查询或调整筛选。';
      list.append(el('p', 'empty', note));
    }
    activeRow();
    if (select && !editing && items.length) await openDoc({ id: items[0].id }, false);
    if (select && !editing && !items.length) showEmpty();
  } catch (e) {
    if (request === listRequest) notify(e.message);
  } finally {
    if (request === listRequest) $('items').removeAttribute('aria-busy');
  }
}
function showEmpty() {
  ++detailRequest;
  history.replaceState({}, '', '/');
  doc = null;
  $('actions').hidden = true;
  $('crumb').replaceChildren();
  $('article').replaceChildren(el('p', 'empty', '选择一条知识以查看详情'));
}
function dirty() {
  return editing && (Object.keys(labels).some(k => $(k).value !== doc[k]) || Boolean($('reason').value));
}
function remember() {
  const existed = Boolean(drafts.get(doc.id));
  const changed = dirty();
  const persisted = !changed || drafts.put(draft());
  if (!changed) drafts.remove(doc.id);
  if (existed !== changed) navigation();
  $('draftState').textContent = !changed ? '修改内容将暂存在此标签页中。' : persisted
    ? '草稿已暂存。关闭此标签页前请保存或另行备份。' : '暂存空间不可用，刷新或关闭页面前请复制草稿。';
  $('draftState').classList.toggle('warn', !persisted);
  return persisted;
}
function canLeave() {
  return !dirty() || remember() || confirm('浏览器无法暂存草稿。仍要离开当前条目？');
}
function forget(id) {
  drafts.remove(id);
  navigation();
}
function resumeDraft(item, saved) {
  const box = el('div', 'draft-note');
  const stale = item.revision !== saved.revision || item.index_hash !== saved.base || item.availability === 'quarantined';
  const label = stale ? '草稿所依据的内容已变化。请先复制草稿并核对最新内容。' :
    '此标签页留有基于修订 ' + saved.revision + ' 的草稿。';
  box.append(el('span', '', label));
  if (!stale) box.append(button('继续编辑', 'flat', () => setEditing(true, saved, saved.reason)));
  box.append(button('复制草稿', 'flat', () => clipboard(JSON.stringify(saved, null, 2))),
    button('删除', 'flat', () => {
      if (!confirm('确定删除本页草稿？')) return;
      forget(item.id);
      paint(item);
      loadList(page, area === 'drafts');
    }));
  return box;
}
async function openDoc(params, focus = true) {
  if (editing && !canLeave()) return;
  const request = ++detailRequest;
  try {
    const item = await api('document', params);
    if (request !== detailRequest) return;
    doc = item;
    history.replaceState({}, '', '?' + new URLSearchParams({ id: doc.id }));
    document.title = doc.title + ' · 仓颉知识库';
    setEditing(false);
    activeRow();
    if (focus) document.body.classList.add('reading');
  } catch (e) {
    if (request === detailRequest) notify(e.message);
  }
}

function sourceLink(value, title) {
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' && !url.username && !url.password) {
      const a = el('a', '', title || url.hostname);
      a.href = url.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.title = url.href;
      return a;
    }
  } catch { /* Some entries only have a human-readable provenance note. */ }
  return el('span', '', value);
}
function paint(item) {
  const article = $('article');
  const category = item.id.startsWith('examples.') ? 'examples' : item.domain;
  const domain = domains[category]?.[0] || '综合索引';
  const meta = el('div', 'meta');
  const type = category === 'examples' && item.kind === 'example-leaf'
    ? domains[item.domain]?.[0] : kinds[item.kind] || item.kind;
  meta.append(el('span', 'tag ' + category, domain));
  if (type && type !== domain) meta.append(el('span', '', type));
  meta.append(el('span', 'version', '修订 ' + item.revision));
  const isolated = item.availability === 'quarantined';
  if (isolated) meta.append(el('span', 'isolated', '已隔离 · 仅供核对'));
  if (item.evidence.length) {
    const anchor = button('依据 ' + item.evidence.length, 'jump', () => {
      article.querySelector('.provenance').scrollIntoView({ block: 'start' });
    });
    anchor.title = '查看资料来源和关联类型';
    meta.append(anchor);
  }
  if (item.children && !editing) meta.append(button(item.children + ' 个子条目 ›', 'children', () => {
    area = 'all';
    scope = item;
    $('search').value = $('kind').value = $('sort').value = $('review').value = '';
    navigation();
    loadList();
  }));
  const copy = button('', 'copy-id', () => clipboard(item.id));
  copy.title = '复制条目 ID';
  copy.append(el('span', '', item.id), icon('copy'));
  const summary = el('div', 'lead');
  inline(summary, item.summary);
  const body = el('div', 'prose');
  renderBody(body, item);
  const headings = [...body.querySelectorAll('h2')];
  if (headings.length >= 3) {
    const outline = el('select', 'outline');
    outline.setAttribute('aria-label', '跳转到章节');
    outline.append(new Option('本页目录', ''));
    headings.forEach((heading, i) => outline.append(new Option(heading.textContent, i)));
    outline.onchange = () => {
      if (!outline.value) return;
      headings[Number(outline.value)].scrollIntoView({ block: 'start' });
      outline.value = '';
    };
    meta.append(outline);
  }
  article.replaceChildren(meta, el('h1', '', item.title), copy, summary, body);

  const saved = drafts.get(item.id);
  if (!editing && saved) article.prepend(resumeDraft(item, saved));
  $('edit').disabled = isolated || Boolean(saved);
  $('edit').title = isolated ? '此声明须经工具链重新核实' : saved ? '请继续编辑或删除本页草稿' : '编辑当前条目';

  const probes = new Map();
  for (const { dataset } of body.querySelectorAll('[data-test-id]')) {
    probes.set(dataset.testId, dataset.testMode);
  }
  if (probes.size) {
    const tests = el('div', 'sources');
    tests.append(el('strong', '', '示例测试'), el('span', '', '点击复制测试 ID。测试模式仅说明验证方式，运行结果以本地报告为准。'));
    for (const [id, mode] of probes) {
      const record = button('', 'copy-id', () => clipboard(id));
      record.append(el('span', '', mode + ' · ' + id), icon('copy'));
      tests.append(record);
    }
    fillIcons(tests);
    article.append(tests);
  }
  const sources = el('div', 'sources provenance');
  sources.append(el('strong', '', '资料来源'));
  const evidenceUrl = ref => ref.url + (ref.anchor ? '#' + ref.anchor : '');
  if (item.source && !item.evidence.some(ref => evidenceUrl(ref) === item.source || item.source === ref.url)) {
    sources.append(sourceLink(item.source));
  }
  const relations = { topic: '主题关联', rule: '规则原文', erratum: '勘误', heading: '章节', package: '包', declaration: '声明' };
  for (const ref of item.evidence) {
    const row = el('div', 'evidence');
    const label = [item.package, ref.title, ref.anchor].filter(Boolean).join(' · ');
    const context = [ref.version, relations[ref.relation] || ref.relation];
    row.append(sourceLink(evidenceUrl(ref), label), el('small', '', context.filter(Boolean).join(' · ')));
    const details = el('details');
    details.append(el('summary', '', '校验指纹'),
      el('span', 'ref-id', '文件 SHA-256　' + ref.sha256),
      el('span', 'ref-id', '片段 SHA-256　' + ref.excerpt_hash));
    row.append(details);
    sources.append(row);
  }
  if (item.evidence.some(ref => ref.relation === 'topic')) {
    sources.append(el('p', 'hint', '主题关联只用于定位相关章节，具体规则请结合原文和工具链核实。'));
  }
  if (item.source || item.evidence.length) article.append(sources);
  if (item.parent_title && !editing) {
    article.append(button('‹  ' + item.parent_title, 'mobile-parent', () => openDoc({ id: item.parent_id })));
  }
  fillIcons(article);

  const crumb = $('crumb');
  crumb.replaceChildren();
  if (item.parent_title) {
    const parent = button(item.parent_title, 'flat', () => openDoc({ id: item.parent_id }));
    parent.disabled = editing;
    parent.title = '查看上级条目 · ' + item.parent_title;
    crumb.append(icon('folder'), parent);
    fillIcons(crumb);
  } else crumb.textContent = '知识库';
  const starred = favorites.has(item.id);
  $('star').setAttribute('aria-pressed', starred);
  $('star').title = starred ? '取消收藏' : '收藏';
  $('star').setAttribute('aria-label', $('star').title);
}
function draft() {
  const form = { id: doc.id, revision: doc.revision, base: doc.index_hash, reason: $('reason').value };
  for (const key of Object.keys(labels)) form[key] = $(key).value;
  return form;
}
function setEditing(value, candidate = doc, reason = '') {
  ++detailRequest;
  editing = value;
  document.body.classList.toggle('editing', editing);
  $('editing').hidden = !editing;
  $('actions').hidden = editing;
  $('editor').hidden = !editing;
  $('article').hidden = editing;
  $('preview').textContent = '预览';
  $('conflict').hidden = true;
  $('scroll').scrollTop = 0;
  paint(doc);
  if (editing) {
    document.body.classList.add('reading');
    for (const k of Object.keys(labels)) $(k).value = candidate[k];
    $('reason').value = reason;
    remember();
    $('title').focus();
  }
}
function modal(title) {
  ++diffRequest;
  $('dialogTitle').textContent = title;
  $('dialogActions').replaceChildren();
  $('contents').replaceChildren();
  $('contents').scrollTop = 0;
  if (!$('dialog').open) $('dialog').showModal();
  return $('contents');
}
function showDiff(changes) {
  const box = $('contents');
  if (!Object.keys(changes).length) box.append(el('p', '', '与当前内容一致。'));
  for (const [field, lines] of Object.entries(changes)) {
    const pre = el('pre', 'diff');
    for (const line of lines) {
      const cls = line.startsWith('+') ? 'added' : line.startsWith('-') ? 'removed' : line.startsWith('@@') ? 'hunk' : '';
      pre.append(el('div', cls, line));
    }
    box.append(el('h3', '', labels[field]), pre);
  }
}
function apiError(e) {
  if (e.status === 409 && editing) {
    $('dialog').close();
    $('conflict').hidden = false;
    $('conflict').replaceChildren(el('p', '', e.message),
      button('复制草稿', 'flat', () => clipboard(JSON.stringify(draft(), null, 2))),
      button('重新载入', 'flat', () => openDoc({ id: doc.id })));
    $('conflict').scrollIntoView({ block: 'nearest' });
  } else if ($('dialog').open) $('contents').prepend(el('p', 'warn', e.message));
  else notify(e.message);
}
async function viewHistory() {
  const list = modal('修订历史');
  const request = diffRequest;
  try {
    const { current, items } = await api('history', { id: doc.id });
    if (request !== diffRequest) return;
    if (!items.length) list.append(el('p', '', '这是初始版本，尚无修订记录。'));
    for (const entry of items) {
      const b = button('', 'record', () => review(entry.revision));
      b.append(el('strong', '', 'r' + entry.revision + ' → r' + (entry.revision + 1)),
        el('small', '', new Date(entry.changed_at).toLocaleString()),
        el('span', '', entry.reason || '未填写说明'));
      list.append(b);
    }
    if (current !== doc.revision) {
      list.prepend(el('p', 'warn', '此条目已有更新，请先重新载入。'));
      $('dialogActions').append(button('重新载入', 'primary', () => {
        $('dialog').close();
        openDoc({ id: doc.id });
      }));
    }
  } catch (e) { apiError(e); }
}
async function review(revision) {
  const restoring = typeof revision === 'number';
  const panel = modal(restoring ? '对比 r' + doc.revision + ' 与 r' + revision : '确认修改');
  const request = diffRequest;
  try {
    let candidate = draft();
    if (restoring) {
      const old = await api('history', { id: doc.id, revision });
      if (request !== diffRequest) return;
      candidate = { ...old, id: doc.id, revision: doc.revision, base: doc.index_hash, reason: '恢复至 r' + revision };
    }
    const changes = await api('diff', {}, candidate);
    if (request !== diffRequest) return;
    panel.append(el('p', '', restoring ? '下方显示恢复旧内容将产生的变化。载入后需再次确认保存。' :
      '本次修改将写入本地数据库。保存后请重新验证相关规则和示例。'));
    showDiff(changes);
    if (restoring && drafts.get(doc.id)) panel.append(el('p', 'hint', '请先处理本页草稿，再载入历史版本。'));
    const buttons = $('dialogActions');
    buttons.append(button(restoring ? '返回历史' : '继续编辑', 'flat', () => restoring ? viewHistory() : $('dialog').close()));
    if (!Object.keys(changes).length || (restoring && drafts.get(doc.id))) return;
    buttons.append(button(restoring ? '载入旧版' : '确认保存', 'primary', async () => {
      if (restoring) {
        $('dialog').close();
        if (drafts.ids().length >= 100) return notify('请先保存或删除部分草稿。');
        setEditing(true, candidate, candidate.reason);
        return;
      }
      for (const b of buttons.children) b.disabled = true;
      $('dismiss').disabled = true;
      try {
        const result = await api('update', {}, candidate);
        $('dialog').close();
        // Mark the submitted draft saved even if the following refresh fails.
        forget(candidate.id);
        doc = { ...doc, ...candidate, revision: result.revision };
        setEditing(false);
        await openDoc({ id: candidate.id });
        notify('已保存至 r' + result.revision + '，请重新运行验证。');
        data = await api('stats');
        navigation();
        await loadList(page, false);
      } catch (e) { apiError(e); }
      finally {
        $('dismiss').disabled = false;
        for (const b of buttons.children) b.disabled = false;
      }
    }));
  } catch (e) { apiError(e); }
}
async function clipboard(value) {
  try {
    await navigator.clipboard.writeText(value);
    notify('已复制');
  } catch { notify('浏览器未允许复制，请手动选择文本。'); }
}
function filterPanel(open) {
  $('filters').setAttribute('aria-expanded', open);
  $('options').hidden = !open;
}
function drawer(open) {
  $('scrim').hidden = !open;
  document.body.classList.toggle('drawer', open);
}
function wire() {
  matchMedia('(max-width: 1050px)').addEventListener('change', () => drawer(false));
  $('openNav').onclick = () => drawer(true);
  $('closeNav').onclick = $('scrim').onclick = () => drawer(false);
  $('back').onclick = () => {
    if (!editing || canLeave()) {
      if (editing) setEditing(false);
      document.body.classList.remove('reading');
    }
  };
  $('filters').onclick = () => filterPanel($('options').hidden);
  $('resetFilters').onclick = () => {
    $('sort').value = $('kind').value = $('review').value = '';
    $('search').value = '';
    scope = null;
    loadList();
  };
  $('review').onchange = $('kind').onchange = $('sort').onchange = () => loadList();
  $('search').oninput = () => {
    clearTimeout(timer);
    ++listRequest;
    timer = setTimeout(loadList, 200);
  };
  $('prev').onclick = () => loadList(page - 1);
  $('next').onclick = () => loadList(page + 1);
  $('star').onclick = () => {
    if (favorites.has(doc.id)) favorites.delete(doc.id);
    else if (favorites.size >= 100) return notify('最多可收藏 100 个条目。');
    else favorites.add(doc.id);
    try { localStorage.setItem(savedKey, JSON.stringify([...favorites])); }
    catch { notify('浏览器不允许存储，本次收藏仅在当前页面有效。'); }
    navigation();
    paint(doc);
    loadList(page, false);
  };
  $('article').onclick = event => {
    const b = event.target.closest('button');
    if (b?.classList.contains('copy-code')) {
      const lines = b.closest('.codebox').querySelectorAll('.code-row');
      clipboard([...lines].map(line => line.textContent).join('\n'));
    } else if (b?.dataset.path) {
      try {
        const url = new URL(b.dataset.path, new URL(doc.path, location.origin));
        openDoc({ path: decodeURIComponent(url.pathname.slice(1)) });
      } catch { notify('引用路径格式错误。'); }
    }
  };
  $('edit').onclick = () => {
    if (drafts.ids().length >= 100) return notify('已有 100 条草稿，请先保存或删除部分草稿。');
    setEditing(true);
  };
  $('editor').oninput = remember;
  $('cancel').onclick = () => {
    if (dirty() && !confirm('取消编辑会删除当前草稿，确定取消？')) return;
    forget(doc.id);
    setEditing(false);
    loadList(page, area === 'drafts');
  };
  $('shelve').onclick = () => {
    if (!remember()) return;
    setEditing(false);
    loadList(page, false);
  };
  const follow = id => {
    $('dialog').close();
    openDoc({ id });
  };
  $('trial').onclick = () => {
    const box = modal('Agent 试查');
    const panel = el('section');
    box.append(panel);
    const scope = domains[area] && area !== 'index' ? area : '';
    tryQuery(panel, api, follow, $('search').value.trim() || doc?.title || '', scope, domains);
  };
  $('references').onclick = () => {
    const box = modal('双向引用');
    const panel = el('section');
    box.append(panel);
    showReferences(panel, api, follow, doc, kinds);
  };
  $('preview').onclick = () => {
    const preview = $('article').hidden;
    $('editor').hidden = preview;
    $('article').hidden = !preview;
    if (preview) {
      const item = { ...doc, ...draft() };
      item.title = item.title.trim();
      item.summary = item.summary.trim();
      item.body = item.body.replace(/^(.*\n# )[^\n]*/, (_, meta) => meta + item.title);
      paint(item);
    }
    $('preview').textContent = preview ? '返回编辑' : '预览';
    $('scroll').scrollTop = 0;
  };
  $('save').onclick = () => {
    if ($('editor').hidden) $('preview').click();
    $('editor').requestSubmit();
  };
  $('editor').onsubmit = e => { e.preventDefault(); review(); };
  $('history').onclick = viewHistory;
  $('dismiss').onclick = () => $('dialog').close();
  $('dialog').oncancel = e => { if ($('dismiss').disabled) e.preventDefault(); };
  $('dialog').onclose = () => { ++diffRequest; };
  $('help').onclick = () => {
    const box = modal('维护指南');
    for (const [title, text] of [
      ['检索知识', '按 / 聚焦搜索。空格分隔的关键词需同时出现，标题和符号优先。分类与类型可叠加筛选。收藏仅保存在本浏览器。'],
      ['Agent 试查', '在已保存的数据库中试查单个问题。切换混合检索和 BM25 可比较排名、签名与匹配线索。'],
      ['双向引用', '点击“引用”核对当前条目的链接与反向链接，修订后请检查其他条目中引用的标题和说明。'],
      ['本页草稿', '修改时在当前标签页暂存，刷新后可继续编辑。若基础修订发生变化，请先复制草稿再手工合并。关闭标签页前请保存或另行备份。'],
      ['核实来源', '点击上级目录浏览相关条目。点击条目 ID 或代码块右上角复制。资料链接指向原始来源，正文预览只支持常用格式。'],
      ['修订与验证', '编辑正文时保留测试元数据，不要改写受保护的签名块。首行标题会随标题栏同步。填写说明后按 Ctrl / ⌘ + S 对比并确认保存。保存后请按仓库说明执行相关测试。'],
      ['恢复历史', '修订记录显示替换旧版时的时间和原因。选择记录可比较当前内容并将旧版载入编辑器，再保存即可创建新的修订。'],
    ]) box.append(el('h3', '', title), el('p', '', text));
  };
  window.addEventListener('keydown', e => {
    if ($('dialog').open || e.isComposing) return;
    if (e.key === 'Escape') drawer(false);
    if (e.key === '/' && !e.target.matches('input,textarea,select') && $('search').offsetWidth) {
      e.preventDefault();
      $('search').focus();
    }
    if (editing && e.key.toLowerCase() === 's' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      $('save').click();
    }
  });
  window.addEventListener('beforeunload', e => {
    if (dirty() || drafts?.ids().length) { e.preventDefault(); e.returnValue = ''; }
  });
}
fillIcons();
wire();
$('actions').hidden = true;
try {
  prepareWorkspace(await api('context'));
  data = await api('stats');
  navigation();
  await loadList(1, !initialId);
  if (initialId) {
    await openDoc({ id: initialId });
    if (!doc) showEmpty();
  }
} catch (e) { notify(e.message); }
