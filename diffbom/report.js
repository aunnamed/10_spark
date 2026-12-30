document.querySelectorAll('.sheet').forEach((sheet) => {
  const areas = sheet.querySelectorAll('.table-wrap');
  if (areas.length !== 2) return;

  const tables = Array.from(areas, (area) => area.querySelector('table'));
  const headers = tables.map((table) => Array.from(table.rows[0].cells));
  const columnWidths = headers[0].map((_, index) => Math.ceil(Math.max(
    ...headers.map((cells) => cells[index].getBoundingClientRect().width),
  )));
  headers.forEach((cells) => cells.forEach((cell, index) => {
    const width = columnWidths[index] + 'px';
    cell.style.width = width;
    cell.style.minWidth = width;
    cell.style.maxWidth = width;
  }));
  tables.forEach((table) => { table.style.tableLayout = 'fixed'; });

  function alignRows() {
    const rowCount = Math.max(...tables.map((table) => table.rows.length));
    // 读写分离：先批量清空，再统一读取，最后批量写入。
    // 逐行读写会让每行都触发一次整表布局，大表下会卡住数秒。
    tables.forEach((table) => {
      for (const row of table.rows) row.style.height = '';
    });
    const heights = new Array(rowCount);
    for (let index = 0; index < rowCount; index++) {
      heights[index] = Math.max(...tables.map((table) => {
        const row = table.rows[index];
        return row ? row.getBoundingClientRect().height : 0;
      }));
    }
    tables.forEach((table) => {
      for (let index = 0; index < table.rows.length; index++) {
        table.rows[index].style.height = heights[index] + 'px';
      }
    });
  }

  let alignTimer = 0;
  function scheduleAlign() {
    clearTimeout(alignTimer);
    alignTimer = setTimeout(alignRows, 120);
  }

  // 先让表格完成首次绘制，再做行高对齐，避免打开报告时白屏
  requestAnimationFrame(() => requestAnimationFrame(alignRows));

  let resizing = false;
  const observer = new ResizeObserver((entries) => {
    if (!resizing) {
      for (const entry of entries) {
        const source = entry.target;
        const target = source === areas[0] ? areas[1] : areas[0];
        const sourceRect = source.getBoundingClientRect();
        const targetRect = target.getBoundingClientRect();
        if (Math.abs(sourceRect.width - targetRect.width) < 2 &&
            Math.abs(sourceRect.height - targetRect.height) < 2) continue;
        resizing = true;
        target.style.width = sourceRect.width + 'px';
        target.style.height = sourceRect.height + 'px';
        requestAnimationFrame(() => { resizing = false; });
        break;
      }
    }
    requestAnimationFrame(scheduleAlign);
  });
  areas.forEach((area) => observer.observe(area));

  let scrolling = false;
  areas.forEach((area) => {
    area.addEventListener('scroll', () => {
      if (scrolling) return;
      const target = area === areas[0] ? areas[1] : areas[0];
      scrolling = true;
      target.scrollLeft = area.scrollLeft;
      target.scrollTop = area.scrollTop;
      requestAnimationFrame(() => { scrolling = false; });
    });
  });
});
