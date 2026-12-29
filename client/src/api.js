// 启动凭据只在当前窗口持有。立即移除地址片段，避免复制链接时携带控制权限。
const launch = new URLSearchParams(location.hash.slice(1));
const start = launch.get('access');
if (start) {
  sessionStorage.setItem('local_access', start);
  if (launch.has('library')) sessionStorage.setItem('library', launch.get('library'));
  history.replaceState(null, '', location.pathname);
}
const token = sessionStorage.getItem('local_access') || '';

async function request(path, body, method) {
  const headers = { Authorization: 'Bearer ' + token };
  if (body !== undefined && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  const res = await fetch(path, {
    method: method || (body === undefined ? 'GET' : 'POST'),
    body,
    headers,
    cache: 'no-store',
    credentials: 'omit',
    redirect: 'error',
  });
  if (!res.ok) {
    const reason = await res.json().catch(() => ({}));
    const error = new Error(reason.detail || '服务暂时不可用，请稍后重试');
    error.status = res.status;
    throw error;
  }
  return res;
}
export function explain(error) {
  return error instanceof TypeError && /fetch|network|load failed/i.test(error.message)
    ? '本机服务连接中断，请重新打开藏页。'
    : error.message || '操作未完成';
}
export async function api(path, body, method) {
  const res = await request(path, body, method);
  return await res.json();
}
export function query(params) {
  return '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null));
}
export async function previewImage(path, type) {
  const response = await request(path);
  const blob = await response.blob();
  return URL.createObjectURL(blob.slice(0, blob.size, type));
}
export async function download(path, filename, large = false) {
  // 允许用户选择位置时，直接将大包写进所选文件，避免前端构建等大的内存副本。
  let handle;
  if (large && window.showSaveFilePicker) {
    try {
      handle = await window.showSaveFilePicker({ suggestedName: filename });
    } catch (error) {
      if (error.name === 'AbortError') return false;
      throw error;
    }
  }
  const res = await request(path);
  if (handle) {
    const sink = await handle.createWritable();
    await res.body.pipeTo(sink);
  } else {
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement('a');
    a.download = filename;
    a.href = url;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  return true;
}
export function connect(library, notify, status) {
  let socket,
    timer,
    stopped = false,
    delay = 500;
  function open() {
    if (stopped) return;
    status('connecting');
    socket = new WebSocket('ws://' + location.host + '/live/' + library);
    socket.onopen = () => socket.send(JSON.stringify({ token }));
    socket.onmessage = ({ data }) => {
      if (stopped) return;
      const rev = JSON.parse(data).rev;
      delay = 500;
      status('live');
      notify(rev);
    };
    socket.onclose = (ev) => {
      if (stopped) return;
      status('offline');
      if (ev.code !== 1008) {
        timer = window.setTimeout(open, delay);
        delay = Math.min(delay * 2, 8000);
      }
    };
  }
  open();
  return () => {
    stopped = true;
    clearTimeout(timer);
    socket?.close();
  };
}
export const kinds = {
  chat: '对话',
  document: '文档',
  memory: '记忆',
  persona: '伙伴人格',
  profile: '个人资料',
  reflection: '伙伴观察',
  image: '图片',
  file: '文件',
};
export const labels = {
  decision: '本人决定',
  promise: '伙伴承诺',
  observation: '伙伴观察',
  suggestion: '智能体提议',
  note: '笔记',
};
export const roles = {
  user: '我',
  assistant: '助手',
  document: '文档',
  memory: '记忆摘记',
  profile: '个人资料',
  persona: '伙伴资料',
  companion: '伙伴观察',
};
export const sourceName = (key) => ({ 文档: '本地文档' })[key] || key;
const pad = (n) => String(n).padStart(2, '0');
export function dateText(ms, full = false) {
  const d = new Date(ms),
    now = new Date();
  const time = pad(d.getHours()) + ':' + pad(d.getMinutes());
  if (full) return d.getFullYear() + ' 年 ' + (d.getMonth() + 1) + ' 月 ' + d.getDate() + ' 日  ' + time;
  if (d.toDateString() === now.toDateString()) return time;
  now.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return '昨天';
  return (
    (d.getFullYear() === now.getFullYear() ? '' : d.getFullYear() + '/') +
    (d.getMonth() + 1) +
    '/' +
    d.getDate()
  );
}
export function sizeText(n) {
  if (!n) return '0 B';
  const i = Math.min(Math.floor(Math.log(n) / Math.log(1024)), 3);
  return +(n / 1024 ** i).toFixed(i ? 1 : 0) + ' ' + ['B', 'KiB', 'MiB', 'GiB'][i];
}
export function backupName(library) {
  const d = new Date();
  return (
    library.replace(/[\\/:*?"<>|]/g, '-') +
    '-' +
    d.getFullYear() +
    pad(d.getMonth() + 1) +
    pad(d.getDate()) +
    '-' +
    pad(d.getHours()) +
    pad(d.getMinutes()) +
    '.zip'
  );
}
export function secondWindow() {
  const params = new URLSearchParams({ access: token, library: sessionStorage.getItem('library') || '' });
  window.open(location.origin + '/#' + params, '_blank', 'noopener,noreferrer');
}
