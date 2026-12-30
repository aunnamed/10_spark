(function () {
  var META = window.CP_META || {};
  var api = META.api || '/m/commentpdf/api/save';
  var busy = false;

  function toast(msg, hold) {
    var el = document.querySelector('.toast');
    if (!el) { return; }
    el.textContent = msg;
    el.classList.add('on');
    clearTimeout(toast.t);
    toast.t = setTimeout(function () { el.classList.remove('on'); }, hold || 2400);
  }

  // 每页用灯箱同一套绘制函数重绘成透明 PNG，后端整页贴图，保证与网页所见一致
  function snapshot(img, list) {
    var wPt = parseFloat(img.getAttribute('data-w'));
    var hPt = parseFloat(img.getAttribute('data-h'));
    if (!(wPt > 0) || !(hPt > 0)) { return ''; }
    var W = Math.min(3600, Math.max(1, Math.round(wPt * 300 / 72)));
    var H = Math.max(1, Math.round(W * hPt / wPt));
    return window.LB_SNAPSHOT(list, W, H);
  }

  // 灯箱按图片 id 存批注，这里换算成 {文件序号: {页码: "data:image/png;base64,…"}} 交给后端
  function collect(items) {
    var byFile = {}, out = [];
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
      var list = items[img.id];
      if (!list || !list.length) { return; }
      var file = parseInt(img.getAttribute('data-f'), 10);
      var page = parseInt(img.getAttribute('data-p'), 10);
      if (file !== file || page !== page) { return; }
      try {
        var png = snapshot(img, list);
        if (png) { (byFile[file] = byFile[file] || {})[page] = png; }
      } catch (err) {
        // 单页导出失败就跳过该页，其余页照常保存
        if (window.console) { console.warn('导出第 ' + (page + 1) + ' 页批注失败', err); }
      }
    });
    Object.keys(byFile).forEach(function (file) {
      out.push({ index: Number(file), pages: byFile[file] });
    });
    return out;
  }

  function fileNames(data) {
    return (data.files || []).map(function (file) { return file.name; }).join('、');
  }

  function renderSaved(data) {
    var box = document.querySelector('.saved');
    if (!box) { return; }
    box.replaceChildren();
    var title = document.createElement('span');
    title.className = 'st';
    title.textContent = '已保存';
    box.appendChild(title);
    (data.files || []).forEach(function (file) {
      var link = document.createElement('a');
      link.className = 'sp';
      link.href = file.url;
      link.target = '_blank';
      link.rel = 'noopener';
      link.title = '下载批注后的 PDF';
      link.textContent = file.name;
      box.appendChild(link);
    });
    if (data.open_folder_token) {
      var folder = document.createElement('a');
      folder.className = 'sp';
      folder.href = '#';
      folder.textContent = '打开文件夹';
      folder.addEventListener('click', function (e) {
        e.preventDefault();
        fetch('/api/open-folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: data.open_folder_token })
        });
      });
      box.appendChild(folder);
    }
    box.classList.add('on');
  }

  window.LB_FAB = '保存为 PDF';
  window.LB_EXPORT_TIP = '把批注写回 PDF';
  window.LB_HINT = '点击放大；灯箱内滚轮缩放，← → 换页，↑ ↓ 换文件，Enter 批注，'
    + '双击文字改字，Ctrl+C / Ctrl+V 复制粘贴批注，Shift 画正圆/正方/直线，Esc / X 关闭';
  // 报告地址带随机令牌，草稿改用固定的报告名，重新生成同名页面后还能接着批注
  window.LB_DRAFT_KEY = 'commentpdf.annos.v1:' + (META.draft || META.title || '');

  window.LB_SAVE = function (items) {
    if (busy) { return Promise.resolve(false); }
    if (location.protocol === 'file:') {
      toast('请从功能页打开这个批注页面，保存才有效');
      return Promise.resolve(false);
    }
    var files = collect(items);
    if (!files.length) {
      toast('还没有可保存的批注');
      return Promise.resolve(false);
    }
    busy = true;
    toast('正在生成 PDF…', 60000);
    return fetch(api, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: META.token, files: files })
    }).then(function (resp) {
      return resp.text().then(function (text) {
        var data = null;
        try { data = JSON.parse(text); } catch (err) { data = null; }
        if (!data) { throw new Error('保存失败：服务返回了非 JSON 内容（HTTP ' + resp.status + '）'); }
        if (!resp.ok || !data.ok) { throw new Error(data.error || ('保存失败：HTTP ' + resp.status)); }
        return data;
      });
    }).then(function (data) {
      busy = false;
      renderSaved(data);
      toast('已保存 ' + fileNames(data));
      return true;
    }).catch(function (err) {
      busy = false;
      toast(err && err.message ? err.message : '保存失败');
      return false;
    });
  };
})();
