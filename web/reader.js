// Deliberately small presentation subset. Content is always inserted as text,
// including HTML, tests and Cangjie generics. Only catalogue-local links navigate.
export function el(tag, cls = '', value = '') {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== '') node.textContent = value;
  return node;
}

const marks = /(\x60\x60[^\n]*?\x60\x60|\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*|\[(?:\x60[^\x60\n]+\x60|[^\x60\]\n])+\]\([^)\n]+\)|\\[<>|_*])/g;

export function inline(parent, text) {
  for (const s of text.split(marks)) {
    if (s.startsWith('\x60\x60') && s.endsWith('\x60\x60')) {
      parent.append(el('code', '', s.slice(2, -2).trim()));
    } else if (s.startsWith('\x60') && s.endsWith('\x60')) {
      parent.append(el('code', '', s.slice(1, -1)));
    } else if (s.startsWith('**') && s.endsWith('**')) {
      parent.append(el('strong', '', s.slice(2, -2)));
    } else if (s.startsWith('[') && s.includes('](') && s.endsWith(')')) {
      const i = s.lastIndexOf('](');
      const label = s.slice(1, i).replaceAll('\x60', '');
      const target = s.slice(i + 2, -1).trim().replace(/^<|>$/g, '');
      if (/^[^:?#]+\.md(?:#.*)?$/i.test(target)) {
        const link = el('button', 'doc-link', label);
        link.dataset.path = target.split('#')[0];
        parent.append(link);
      } else {
        parent.append(label);
      }
    } else parent.append(s.replace(/^\\([<>|_*])$/, '$1'));
  }
}

const tokens = /(\/\/.*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:import|package|public|private|protected|internal|const|class|func|let|var|case|match|for|in|while|return|main|if|else|try|catch|throw|spawn|enum|struct|mut|static|interface|true|false|where)\b|\b[A-Z]\w*\b|\b\d+(?:\.\d+)?\b)/g;
function highlight(node, text) {
  text.split(tokens).forEach((part, i) => {
    if (i % 2 === 0) return node.append(part);
    const style = part.startsWith('//') ? 'comment' : /^["']/.test(part) ? 'string' :
      /^\d/.test(part) ? 'number' : /^[A-Z]/.test(part) ? 'type' : 'keyword';
    node.append(el('span', style, part));
  });
}

function codeBlock(info, lines) {
  const lang = info.split(/\s/)[0].toLowerCase();
  const cangjie = ['cangjie', 'cj'].includes(lang);
  const box = el('div', 'codebox');
  const bar = el('div', 'codebar');
  bar.append(el('span', '', cangjie ? 'Cangjie' : (lang || 'text')));
  const test = info.match(/\bcjtest=(\S+)/);
  const modes = { syntax: '语法检查', compile: '编译测试', run: '运行测试', project: '工程测试',
    expect: '预期结果', skip: '跳过测试', file: '工程文件' };
  const identifier = info.match(/(?:^|\s)id=["']?([\w.-]+)/);
  if (test && identifier && ['syntax', 'compile', 'run', 'project'].includes(test[1])) {
    box.dataset.testId = identifier[1];
    box.dataset.testMode = test[1];
  }
  if (test) bar.append(el('small', '', modes[test[1]] || test[1]));
  else if (/\brole=signature\b/.test(info)) bar.append(el('small', '', '签名'));
  const button = el('button', 'copy-code icon-only');
  button.title = '复制代码';
  button.setAttribute('aria-label', button.title);
  button.dataset.i = 'copy';
  bar.append(button);
  const pre = el('pre', cangjie ? 'numbered' : '');
  for (const line of lines) {
    const row = el('div', 'code-row');
    if (cangjie) highlight(row, line);
    else row.textContent = line;
    pre.append(row);
  }
  box.append(bar, pre);
  return box;
}

function table(lines) {
  const wrap = el('div', 'table-wrap');
  const box = el('table');
  const cells = line => line.trim().slice(1).replace(/\|$/, '').split(/(?<!\\)\|/);
  const headers = cells(lines[0]);
  for (const [i, line] of lines.entries()) {
    if (i === 1) continue;
    const row = box.insertRow();
    let fields = cells(line);
    // Keep unescaped bitwise-or operators inside signatures.
    if (fields.length > headers.length) {
      const n = fields.length - headers.length + 1;
      fields = [fields.slice(0, n).join('|'), ...fields.slice(n)];
    }
    for (const value of fields) {
      const cell = el(i === 0 ? 'th' : 'td');
      inline(cell, value.trim());
      row.append(cell);
    }
  }
  wrap.append(box);
  return wrap;
}

export function renderBody(parent, doc) {
  const lines = doc.body.replace(/\r\n/g, '\n')
    .replace(/^(?:<!-- cj-doc [^\n]+-->\s*)?(?:# [^\n]+\s*)?(?:\[←[^\n]+\]\([^\n]+\)\s*)?/, '')
    .trim().split('\n');
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line || line === '---' || (!i && line === doc.summary.trim())) continue;
    const heading = line.match(/^#{1,6}\s+(.+)$/);
    const fence = line.match(/^(?:\x60{3,}|~{3,})/)?.[0];
    if (fence) {
      const code = [];
      while (++i < lines.length) {
        const end = lines[i].trim();
        if (end.startsWith(fence) && /^(?:\x60+|~+)$/.test(end)) break;
        code.push(lines[i]);
      }
      parent.append(codeBlock(line.slice(fence.length).trim(), code));
    } else if (heading) {
      const title = el(line.startsWith('###') ? 'h3' : 'h2');
      inline(title, heading[1]);
      parent.append(title);
    } else if (line.startsWith('|') && /^\s*\|[\s:|-]+\|/.test(lines[i + 1])) {
      const body = [line];
      while (lines[i + 1]?.trim().startsWith('|')) body.push(lines[++i]);
      parent.append(table(body));
    } else if (/^[-*] /.test(line)) {
      const list = el('ul');
      do {
        const item = el('li');
        inline(item, lines[i].trim().slice(2));
        list.append(item);
      } while (/^[-*] /.test(lines[i + 1]?.trim()) && ++i);
      parent.append(list);
    } else {
      const p = el(line.startsWith('>') ? 'blockquote' : 'p');
      inline(p, line.replace(/^>\s?/, ''));
      parent.append(p);
    }
  }
}
