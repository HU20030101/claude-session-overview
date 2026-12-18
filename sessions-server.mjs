#!/usr/bin/env node
// 对话总览（网页版）—— 本地小服务，把散落在各个文件夹里的 Claude 对话汇成一个页面
//
//   node sessions-server.mjs          启动服务并打开浏览器
//   node sessions-server.mjs --no-open  只启动服务，不打开浏览器
//
// 数据只读本机的 ~/.claude/projects，不外传；改名字存在 session-names.json，
// 删除只是把 .jsonl 挪到 tools/trash/，随时能捞回来。

import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const HOME = process.env.USERPROFILE || process.env.HOME;
const PROJECTS = path.join(HOME, '.claude', 'projects');
const NAMES_FILE = path.join(HERE, 'session-names.json');
const TRASH_DIR = path.join(HERE, 'trash');
const UI_FILE = path.join(HERE, 'sessions-ui.html');
const PORT = 8787;

// 黑窗口的标题（.cmd 里不写中文，中文放在这里设，避免编码乱码）
try {
  process.title = '对话总览  ·  关掉此窗口即退出';
} catch {}

// ────────────────────────────── 名字表 ──────────────────────────────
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

// ────────────────────────────── 扫描对话 ──────────────────────────────
// 缓存：同一个文件没改过就不再重复解析（大的对话文件有好几 MB）
const cache = new Map();

function readSession(file) {
  let stat;
  try {
    stat = fs.statSync(file);
  } catch {
    return null;
  }
  const key = stat.size + ':' + stat.mtimeMs;
  const hit = cache.get(file);
  if (hit && hit.key === key) return hit.data;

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
    if (!title && typeof o.aiTitle === 'string' && o.aiTitle.trim()) title = o.aiTitle.trim();
    // 只认"最开始"的工作目录：它才是这个对话真正的家。
    // 聊到后面目录可能会漂（比如中途 cd 过），漂了的地方还原不出这个对话。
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

  if (msgs < 2) return null; // 只有开场白、没实际聊过的，不列出来

  const data = {
    id: path.basename(file, '.jsonl'),
    title: (title || firstPrompt || '(无标题)').replace(/\s+/g, ' ').trim().slice(0, 120),
    cwd: cwd || HOME,
    ts,
    msgs,
    file,
    size: stat.size,
  };
  cache.set(file, { key, data });
  return data;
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

// 文件夹短名：C:\Users\me\Desktop\demo  →  桌面 \ demo
function prettyDir(dir) {
  let p = dir.replace(/[\\/]+$/, '');
  const home = HOME.replace(/[\\/]+$/, '');
  if (p.toLowerCase() === home.toLowerCase()) return '主目录';
  if (p.toLowerCase().startsWith(home.toLowerCase() + path.sep)) {
    p = p.slice(home.length + 1);
  }
  const parts = p.split(/[\\/]/).filter(Boolean);
  const map = { Desktop: '桌面', Documents: '文档', Downloads: '下载', Videos: '视频' };
  return parts.map((x) => map[x] || x).join(' / ');
}

// ────────────────────────────── 开新窗口 ──────────────────────────────
// 在指定文件夹里新开一个终端窗口跑 claude。
// 优先用 Windows Terminal（好看、支持中文和标签页）；它要是没装，
// spawn 会异步报 ENOENT，那时再回退到普通 cmd 窗口。
function launchTerminal(dir, claudeArgs) {
  const cwd = dir && fs.existsSync(dir) ? dir : HOME;
  const inner = ['claude', ...claudeArgs].join(' ');

  function plainCmd() {
    try {
      const p = spawn('cmd.exe', ['/c', 'start', '', 'cmd.exe', '/k', inner], {
        cwd,
        detached: true,
        stdio: 'ignore',
      });
      p.on('error', () => {});
      p.unref();
      return true;
    } catch {
      return false;
    }
  }

  try {
    const p = spawn('wt.exe', ['-d', cwd, '--', 'cmd.exe', '/k', inner], {
      detached: true,
      stdio: 'ignore',
    });
    let fellBack = false;
    p.on('error', () => {
      if (!fellBack) {
        fellBack = true;
        plainCmd();
      }
    });
    p.unref();
    return true;
  } catch {
    return plainCmd();
  }
}

// ────────────────────────────── HTTP ──────────────────────────────
function send(res, code, body, type) {
  res.writeHead(code, {
    'Content-Type': type || 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve) => {
    let s = '';
    req.on('data', (c) => (s += c));
    req.on('end', () => {
      try {
        resolve(JSON.parse(s || '{}'));
      } catch {
        resolve({});
      }
    });
  });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  const p = url.pathname;

  if (p === '/api/ping') return send(res, 200, JSON.stringify({ ok: true, app: 'session-overview' }));

  if (p === '/api/sessions') {
    const names = loadNames();
    const list = scan().map((s) => ({
      id: s.id,
      title: names[s.id] || s.title,
      autoTitle: s.title,
      renamed: Boolean(names[s.id]),
      cwd: s.cwd,
      dir: prettyDir(s.cwd),
      ts: s.ts,
      msgs: s.msgs,
    }));
    return send(res, 200, JSON.stringify({ sessions: list }));
  }

  if (p === '/api/open' && req.method === 'POST') {
    const b = await readBody(req);
    const s = scan().find((x) => x.id === b.id);
    if (!s) return send(res, 404, JSON.stringify({ ok: false, error: '找不到这个对话' }));
    const ok = launchTerminal(s.cwd, ['--resume', s.id]);
    return send(res, ok ? 200 : 500, JSON.stringify({ ok, dir: prettyDir(s.cwd) }));
  }

  if (p === '/api/new' && req.method === 'POST') {
    const b = await readBody(req);
    const dir = b.dir && fs.existsSync(b.dir) ? b.dir : HOME;
    const ok = launchTerminal(dir, []);
    return send(res, ok ? 200 : 500, JSON.stringify({ ok, dir: prettyDir(dir) }));
  }

  if (p === '/api/rename' && req.method === 'POST') {
    const b = await readBody(req);
    if (!b.id) return send(res, 400, JSON.stringify({ ok: false }));
    const names = loadNames();
    const v = String(b.name || '').trim();
    if (v) names[b.id] = v;
    else delete names[b.id]; // 清空 = 恢复自动标题
    saveNames(names);
    return send(res, 200, JSON.stringify({ ok: true }));
  }

  if (p === '/api/delete' && req.method === 'POST') {
    const b = await readBody(req);
    const s = scan().find((x) => x.id === b.id);
    if (!s) return send(res, 404, JSON.stringify({ ok: false, error: '找不到这个对话' }));
    try {
      fs.mkdirSync(TRASH_DIR, { recursive: true });
      const dest = path.join(TRASH_DIR, path.basename(s.file));
      fs.renameSync(s.file, dest);
      cache.delete(s.file);
      const names = loadNames();
      delete names[s.id];
      saveNames(names);
      return send(res, 200, JSON.stringify({ ok: true }));
    } catch (e) {
      return send(res, 500, JSON.stringify({ ok: false, error: String(e.message) }));
    }
  }

  // 页面本体
  if (p === '/' || p === '/index.html') {
    try {
      const html = fs.readFileSync(UI_FILE, 'utf8');
      return send(res, 200, html, 'text/html; charset=utf-8');
    } catch (e) {
      return send(res, 500, '页面文件丢失：' + UI_FILE, 'text/plain; charset=utf-8');
    }
  }

  send(res, 404, JSON.stringify({ ok: false }));
});

// ────────────────────────────── 启动 ──────────────────────────────
function openBrowser() {
  try {
    const p = spawn('cmd.exe', ['/c', 'start', '', `http://127.0.0.1:${PORT}/`], {
      detached: true,
      stdio: 'ignore',
    });
    p.on('error', () => {});
    p.unref();
  } catch {}
}

// 端口被占了：如果是我们自己已经在跑，就直接开浏览器，不重复起服务
function probeExisting() {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port: PORT, path: '/api/ping', timeout: 1200 }, (r) => {
      let s = '';
      r.on('data', (c) => (s += c));
      r.on('end', () => {
        try {
          resolve(JSON.parse(s).app === 'session-overview');
        } catch {
          resolve(false);
        }
      });
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
  });
}

const wantOpen = !process.argv.includes('--no-open');

(async () => {
  if (await probeExisting()) {
    console.log('对话总览已经在运行，直接打开页面。');
    if (wantOpen) openBrowser();
    process.exit(0);
  }

  server.on('error', (e) => {
    if (e.code === 'EADDRINUSE') {
      console.error(`端口 ${PORT} 被别的程序占用了。请先关掉占用它的程序再试。`);
    } else {
      console.error('启动失败：' + e.message);
    }
    process.exit(1);
  });

  server.listen(PORT, '127.0.0.1', () => {
    console.log('');
    console.log('  对话总览已启动');
    console.log(`  页面地址：http://127.0.0.1:${PORT}/`);
    console.log('');
    console.log('  这个窗口别关，关掉页面就打不开了。');
    console.log('  用完直接关掉这个窗口即可。');
    console.log('');
    if (wantOpen) openBrowser();
  });
})();
