#!/usr/bin/env node
// 对话总览 —— 把散落在各个文件夹里的 Claude 对话列在一起，挑一个接着聊
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { spawn } from 'node:child_process';

const HOME = process.env.USERPROFILE || process.env.HOME;
const PROJECTS = path.join(HOME, '.claude', 'projects');
const NAMES_FILE = path.join(HOME, '.claude', 'tools', 'session-names.json');
const DEFAULT_DIR = HOME;

// ---------- 小工具：中英文混排对齐 ----------
const WIDE = /[ᄀ-ᅟ⺀-꓏가-힣豈-﫿︰-﹯＀-｠￠-￦]/;
const w = (s) => [...s].reduce((n, c) => n + (WIDE.test(c) ? 2 : 1), 0);
const pad = (s, n) => (w(s) >= n ? s : s + ' '.repeat(n - w(s)));
const cut = (s, n) => {
  let out = '';
  let used = 0;
  for (const c of s) {
    const cw = WIDE.test(c) ? 2 : 1;
    if (used + cw > n) return out + '…';
    used += cw;
    out += c;
  }
  return out;
};

// ---------- 自定义名字（不动原文件，另存一份对照表）----------
function loadNames() {
  try {
    return JSON.parse(fs.readFileSync(NAMES_FILE, 'utf8'));
  } catch {
    return {};
  }
}
function saveNames(obj) {
  fs.mkdirSync(path.dirname(NAMES_FILE), { recursive: true });
  fs.writeFileSync(NAMES_FILE, JSON.stringify(obj, null, 2), 'utf8');
}

// ---------- 扫描所有对话 ----------
function readSession(file) {
  let raw;
  try {
    raw = fs.readFileSync(file, 'utf8');
  } catch {
    return null;
  }

  let title = null;
  let cwd = null;
  let ts = null;
  let firstPrompt = null;
  let msgs = 0;

  for (const line of raw.split('\n')) {
    if (!line) continue;
    let o;
    try {
      o = JSON.parse(line);
    } catch {
      continue;
    }
    if (!title && typeof o.aiTitle === 'string') title = o.aiTitle.trim();
    // 只认"最开始"的工作目录：它才是这个对话真正的家。
    // 聊到后面目录可能会漂（比如中途 cd 过），漂了的地方没法用它来还原对话。
    if (!cwd && o.cwd) cwd = o.cwd;
    if (o.timestamp) ts = o.timestamp;
    if (o.type === 'user' || o.type === 'assistant') msgs += 1;
    if (!firstPrompt && o.type === 'user') {
      const c = o.message && o.message.content;
      const t =
        typeof c === 'string'
          ? c
          : Array.isArray(c)
            ? (c.find((x) => x.type === 'text') || {}).text || ''
            : '';
      if (t && !t.startsWith('<') && !t.startsWith('Caveat:')) firstPrompt = t;
    }
  }

  if (msgs < 2) return null; // 只有一句开场白、没实际聊过的，不列出来

  return {
    id: path.basename(file, '.jsonl'),
    title: (title || firstPrompt || '(无标题)').replace(/\s+/g, ' ').trim(),
    cwd: cwd || HOME,
    ts,
    msgs,
  };
}

function scan() {
  const all = [];
  let dirs = [];
  try {
    dirs = fs.readdirSync(PROJECTS, { withFileTypes: true }).filter((d) => d.isDirectory());
  } catch {
    return all;
  }

  for (const d of dirs) {
    const dir = path.join(PROJECTS, d.name);
    let files = [];
    try {
      files = fs.readdirSync(dir).filter((f) => f.endsWith('.jsonl'));
    } catch {
      continue;
    }
    for (const f of files) {
      const s = readSession(path.join(dir, f));
      if (s) all.push(s);
    }
  }

  all.sort((a, b) => String(b.ts || '').localeCompare(String(a.ts || '')));
  return all;
}

// ---------- 显示 ----------
function when(ts) {
  if (!ts) return '     --     ';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return '     --     ';
  const p = (n) => String(n).padStart(2, '0');
  const today = new Date();
  const sameDay =
    d.getFullYear() === today.getFullYear() &&
    d.getMonth() === today.getMonth() &&
    d.getDate() === today.getDate();
  return (sameDay ? '今天 ' : `${p(d.getMonth() + 1)}-${p(d.getDate())} `) + `${p(d.getHours())}:${p(d.getMinutes())}`;
}

function shortDir(dir) {
  const h = HOME.replace(/\\/g, '\\');
  return dir.replace(new RegExp('^' + h.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\\\?', 'i'), '') || '(主目录)';
}

function render(list, names) {
  console.log('');
  console.log('  ' + pad('序号', 6) + pad('标题', 40) + pad('最后聊', 13) + '文件夹');
  console.log('  ' + '─'.repeat(84));
  list.forEach((s, i) => {
    const name = names[s.id] || s.title;
    console.log(
      '  ' +
        pad(String(i + 1), 6) +
        pad(cut(name, 38), 40) +
        pad(when(s.ts), 13) +
        cut(shortDir(s.cwd), 40)
    );
  });
  console.log('');
}

// ---------- 启动 ----------
function launch(session) {
  const dir = session && fs.existsSync(session.cwd) ? session.cwd : DEFAULT_DIR;
  const args = session ? ['--resume', session.id] : [];
  console.log('');
  console.log(session ? `▶ 接着聊：${session.title}` : '▶ 新建对话');
  console.log(`  文件夹：${dir}`);
  console.log('  （Claude 关掉后就回到这里，窗口会自动关闭）');
  console.log('');
  rl.close();
  const child = spawn('claude', args, { cwd: dir, stdio: 'inherit', shell: true });
  child.on('exit', () => process.exit(0));
  child.on('error', (e) => {
    console.error('启动失败：' + e.message);
    process.exit(1);
  });
}

// ---------- 主流程 ----------
const names = loadNames();
const everything = scan();

if (everything.length === 0) {
  console.log('\n还没找到任何对话记录。');
  process.exit(0);
}

let list = everything;

const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
const ask = (q) => new Promise((res) => rl.question(q, res));

console.log('\n═══ 对话总览 ═══');
console.log(`共找到 ${everything.length} 个对话。`);
render(list, names);

const HELP =
  '\n输入序号 = 接着聊　|　直接打字 = 搜索　|　r 序号 新名字 = 改名　|　n = 新建对话　|　回车 = 退出\n> ';

for (;;) {
  const ans = (await ask(HELP)).trim();

  if (ans === '') {
    rl.close();
    break;
  }

  if (/^n$/i.test(ans)) {
    launch(null);
    break;
  }

  const rename = ans.match(/^r\s+(\d+)\s+(.+)$/i);
  if (rename) {
    const idx = Number(rename[1]) - 1;
    if (list[idx]) {
      names[list[idx].id] = rename[2].trim();
      saveNames(names);
      console.log(`\n✔ 已改名为：${names[list[idx].id]}`);
      render(list, names);
    } else {
      console.log('\n没有这个序号。');
    }
    continue;
  }

  const num = Number(ans);
  if (Number.isInteger(num) && num >= 1 && num <= list.length) {
    launch(list[num - 1]);
    break;
  }

  // 当成关键词搜索
  const kw = ans.toLowerCase();
  const hit = everything.filter(
    (s) =>
      (names[s.id] || '').toLowerCase().includes(kw) ||
      s.title.toLowerCase().includes(kw) ||
      s.cwd.toLowerCase().includes(kw)
  );

  if (hit.length === 0) {
    console.log(`\n没找到含"${ans}"的对话。`);
  } else {
    list = hit;
    console.log(`\n找到 ${hit.length} 个：`);
    render(list, names);
  }
}
