/* 功能页共用：请求封装、原生选择框、路径输入自动补全。 */

async function postJson(url, body) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok || !payload.ok) {
    throw new Error(payload.error || `请求失败（${response.status}）`);
  }
  return payload;
}

async function pickPath(options) {
  const payload = await postJson('/api/browse', options);
  return payload.path || '';
}

async function pickPaths(options) {
  const payload = await postJson('/api/browse', Object.assign({}, options, { multiple: true }));
  return payload.paths || [];
}

async function openFolder(token) {
  if (!token) throw new Error('文件夹信息已失效，请重新执行操作。');
  await postJson('/api/open-folder', { token });
}

let progressEl = null;

function ensureProgress() {
  if (progressEl) return progressEl;
  progressEl = document.createElement('div');
  progressEl.className = 'page-progress';
  progressEl.hidden = true;
  progressEl.innerHTML = '<div class="page-progress-bar"></div>';
  document.body.appendChild(progressEl);
  return progressEl;
}

function showProgress() {
  const el = ensureProgress();
  el.hidden = false;
  el.classList.add('active');
}

function hideProgress() {
  if (!progressEl) return;
  progressEl.classList.remove('active');
  progressEl.hidden = true;
}

function attachComplete(input, kind) {
  const wrap = input.closest('.path-wrap');
  if (!wrap) return;
  let list = null;
  let items = [];
  let activeIndex = -1;
  let timer = null;
  let suppress = false;

  const tagText = { pdf: 'PDF', csv: 'CSV', bom: 'PDF/CSV', 'bom-compare': 'BOM' };

  function close() {
    if (list) list.remove();
    list = null;
    items = [];
    activeIndex = -1;
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(query, 200);
  }

  async function query() {
    const value = input.value;
    try {
      const payload = await postJson('/api/fs/complete', { path: value, kind });
      if (input.value !== value) return;  // 输入已变化，放弃旧结果
      render(payload.items || []);
    } catch (error) {
      close();
    }
  }

  function render(nextItems) {
    close();
    if (!nextItems.length || document.activeElement !== input) return;
    items = nextItems;
    list = document.createElement('div');
    list.className = 'complete-list';
    items.forEach((item, index) => {
      const row = document.createElement('div');
      row.className = 'item';
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = item.is_dir ? '目录' : (tagText[kind] || '文件');
      const text = document.createElement('span');
      text.textContent = item.name;
      row.append(tag, text);
      row.addEventListener('mousedown', (event) => {
        event.preventDefault();  // 避免输入框失焦
        choose(index);
      });
      list.appendChild(row);
    });
    wrap.appendChild(list);
  }

  function highlight() {
    if (!list) return;
    list.querySelectorAll('.item').forEach((row, index) => {
      row.classList.toggle('active', index === activeIndex);
      if (index === activeIndex) row.scrollIntoView({ block: 'nearest' });
    });
  }

  function choose(index) {
    const item = items[index];
    if (!item) return;
    suppress = true;
    input.value = item.path;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    close();
    if (item.is_dir) {
      input.focus();
      schedule();  // 目录：继续补全下一级
    }
  }

  input.addEventListener('input', () => {
    if (suppress) {
      suppress = false;
      return;
    }
    schedule();
  });

  input.addEventListener('keydown', (event) => {
    if (!list) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      activeIndex = (activeIndex + step + items.length) % items.length;
      highlight();
    } else if (event.key === 'Enter') {
      if (items.length) {
        event.preventDefault();
        choose(activeIndex >= 0 ? activeIndex : 0);
      }
    } else if (event.key === 'Escape') {
      close();
    }
  });

  input.addEventListener('blur', () => {
    setTimeout(close, 150);
  });
}
