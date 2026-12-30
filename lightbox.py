"""报告页的共享前端：页面样式与灯箱（含批注引擎）。

diffpdf 的比对报告和 commentpdf 的批注页面都内联同一份 CSS 与 LIGHTBOX，
两处的排版、灯箱和批注操作完全一致；样式与脚本整段内联进 HTML，模块目录
不额外提供静态文件，在线更新只需同步 .py。

页面若需要不同的文案或保存方式，在引入 LIGHTBOX 之前设置 window.LB_* ：
LB_FAB / LB_EXPORT_TIP / LB_HINT / LB_DRAFT_KEY / LB_SAVE（详见灯箱脚本内的说明）。
"""

CSS = """*{box-sizing:border-box}
body{min-height:100vh;margin:0;padding:30px 24px 60px;background:#fff;color:#1d2129;
 font:14px/1.5 -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif}
.deck{max-width:1080px;margin:0 auto}
.files{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);
 align-items:center;gap:10px;padding-bottom:14px;
 margin-bottom:24px;border-bottom:1px solid #e8eaef;font-size:13px;color:#4e5969}
.files b{font-weight:600;color:#1d2129;word-break:break-all}
.files>.dir{min-width:0;overflow-wrap:anywhere}
.files>.fl{white-space:normal;overflow-wrap:anywhere}
.files>.dir:last-child,.files>.fl:last-child{justify-self:end;text-align:right}
.files .to{color:#a8adb8;font-size:18px;line-height:1;text-align:center}
.sum{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline;padding:10px 14px;
 margin:-8px 0 22px;border-radius:8px;background:#f6f7fa;color:#4e5969;font-size:12.5px}
.sum b{color:#1d2129;font-weight:600}
.sumsub{color:#8f959e;font-size:11.5px}
.metabox{margin:0 0 22px;padding:10px 14px;border:1px solid #e8eaef;border-left:3px solid #f0a020;
 border-radius:6px;background:#fffdf7;font-size:12px}
.metatitle{margin-bottom:6px;color:#a8874a;font-weight:600;font-size:11.5px}
.metabox table{border-collapse:collapse;width:100%}
.metabox th{width:1%;white-space:nowrap;text-align:left;padding:2px 10px 2px 0;
 color:#8f959e;font-weight:500;vertical-align:top}
.metabox td{padding:2px 0;color:#3d4249;word-break:break-all;vertical-align:top}
.metabox td.ma{color:#c82828}
.metabox td.mb{color:#1a8b4a}
.metabox td.to{width:1%;padding:2px 8px;color:#c2c7d0}
.pgh .sz{flex:0 0 auto;color:#a8874a;font-size:11.5px}
.pgh .err{color:#c82828}
.pg{margin-bottom:32px}
.pgh{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:7px;
 font-size:12px;color:#8f959e;gap:12px;flex-wrap:wrap}
.pgh span:first-child{overflow-wrap:anywhere;min-width:0}
.pgh .cl{color:#c82828}
.pgh .cr{color:#1a8b4a}
.pgh .ar{color:#b9bec7}
.pgh .ratio{flex:0 0 auto}
.pgh .ratio{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
 font-size:12.5px;font-weight:600;color:#c0392b}
#lb .anno{position:absolute;inset:0;z-index:2;pointer-events:none;
 touch-action:none;-ms-touch-action:none}
#lb .anno.draw{pointer-events:auto;cursor:crosshair}
#lb .bar{position:absolute;z-index:6;left:50%;top:12px;transform:translateX(-50%);
 display:flex;align-items:center;gap:6px;width:max-content;max-width:calc(100% - 210px);
 padding:5px 8px;border-radius:12px;background:var(--lb-fill);
 border:1px solid var(--lb-line);box-shadow:0 8px 30px rgba(0,0,0,.4)}
#lb .tb{height:30px;min-width:34px;padding:0 8px;display:inline-flex;align-items:center;
 justify-content:center;gap:5px;border:1px solid var(--lb-line);border-radius:7px;
 background:var(--lb-ctl);color:#eef0f4;font-size:12.5px;line-height:1;cursor:pointer}
#lb .tb:hover{background:var(--lb-hover)}
#lb .tb.act{background:#2f6cf6;border-color:#2f6cf6;color:#fff}
#lb .tb i{font-style:normal;font-size:10px;opacity:.75}
#lb .tb svg{width:16px;height:16px;display:block;pointer-events:none}
#lb .sep{width:1px;height:20px;background:var(--lb-line);margin:0 1px}
#lb .fly{position:absolute;z-index:7;left:50%;top:54px;transform:translateX(-50%);
 display:none;align-items:center;gap:8px;width:max-content;max-width:calc(100% - 190px);
 padding:6px 9px;border-radius:10px;background:var(--lb-fill);
 border:1px solid var(--lb-line);box-shadow:0 10px 34px rgba(0,0,0,.5)}
#lb .fly.on{display:flex}
#lb .efly{flex-direction:column;align-items:stretch;gap:4px;padding:5px 6px}
#lb .efly .tb{height:32px;justify-content:flex-start;padding:0 10px}
#lb .fly .tb{height:28px;min-width:30px}
#lb .fg{display:flex;align-items:center;gap:5px;color:#aeb5c1;font-size:11.5px;white-space:nowrap}
#lb .num{width:46px;height:22px;padding:0 5px;border:1px solid var(--lb-line);
 border-radius:5px;background:var(--lb-ctl);color:#f0f2f6;font-size:12px;
 font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;text-align:center;outline:none}
#lb .sws{display:inline-flex;align-items:center;gap:4px}
#lb .sw{width:18px;height:18px;padding:0;border:1px solid rgba(255,255,255,.3);
 border-radius:50%;cursor:pointer;box-shadow:inset 0 0 0 1px rgba(0,0,0,.32);
 transition:transform .12s,box-shadow .12s}
#lb .sw:hover{transform:scale(1.1)}
/* 选中圈用固定中性灰：#8d949e，比面板(#101217)亮得多，又比白/彩色块暗一档 */
#lb .sw.act{transform:scale(1.06);
 box-shadow:inset 0 0 0 1px rgba(0,0,0,.32),0 0 0 2px #8d949e}
#lb .cw.act{color:#ffd400;border-color:#ffd400;border-style:solid}
#lb .cw{width:26px;height:22px;padding:0;border:1px dashed var(--lb-line);border-radius:5px;
 background:var(--lb-ctl);display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
#lb .cw:hover{background:var(--lb-hover)}
#lb .dr{width:14px;height:14px;border-radius:50%;display:block;
 background:conic-gradient(#e8352e,#f0a020,#e8c93a,#3fa844,#2aa7c4,#2f6cf6,#8a4bd6,#e8352e);
 box-shadow:inset 0 0 0 1px rgba(0,0,0,.3)}
#lb .rng{width:70px;height:16px;accent-color:#2f6cf6;background:none}
#lb .fg i{font-style:normal;min-width:20px;padding:1px 4px;text-align:center;color:#e6e9ef;
 background:var(--lb-ctl);border-radius:4px;font-size:11px}
#lb .wheel{position:absolute;z-index:9;left:50%;top:96px;transform:translateX(-50%);
 display:none;flex-direction:column;gap:7px;padding:10px;border-radius:11px;
 background:var(--lb-fill);border:1px solid var(--lb-line);
 box-shadow:0 14px 40px rgba(0,0,0,.55)}
#lb .wheel.on{display:flex}
#lb .wheel canvas{width:150px;height:150px;border-radius:8px;cursor:crosshair;display:block}
#lb .wbot{display:flex;align-items:center;gap:8px;justify-content:center}
#lb .wbot input{width:104px;accent-color:#2f6cf6}
#lb .wbot button{height:22px;padding:0 9px;border:1px solid var(--lb-line);
 border-radius:5px;background:#2f6cf6;color:#fff;font-size:11.5px;cursor:pointer}
#lb .prev-c{width:22px;height:22px;border-radius:5px;border:1px solid var(--lb-line);
 box-shadow:inset 0 0 0 1px rgba(0,0,0,.35)}
#lb .txtin{position:absolute;z-index:8;display:none;width:120px;height:18px;padding:0 1px;
 border:1px dashed #e8352e;border-radius:3px;background:var(--lb-fill);color:#fff;
 outline:none;box-sizing:border-box;line-height:1.16;font-weight:600;
 font-family:-apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif}
#lb .txtin::placeholder{color:transparent}
#lb .caret{min-width:16px;padding:0 2px}
#lb .cf{position:absolute;inset:0;z-index:10;display:none;align-items:center;justify-content:center;
 background:rgba(8,10,14,.55)}
#lb .cf.on{display:flex}
.fab{position:fixed;right:22px;bottom:22px;z-index:40;display:none;height:38px;padding:0 16px;
 border-radius:19px;border:1px solid rgba(0,0,0,.08);background:#2f6cf6;color:#fff;font-size:13px;
 cursor:pointer;box-shadow:0 8px 24px rgba(47,108,246,.35);font-family:inherit}
.fab:hover{background:#255ee0}
.fab.on{display:block}
/* 用 ~ 而不是 +：提示条 .toast 插在 #lb 和 .fab 之间，相邻兄弟选择器会失效，
   灯箱打开时右下角会残留一个被遮住的蓝色按钮。 */
#lb.on ~ .fab{display:none}
/* 主视图左下角：带批注图片导航，与右下角导出按钮对称 */
.annav{position:fixed;left:22px;bottom:22px;z-index:40;display:none;align-items:center;gap:2px;
 height:38px;padding:0 4px;border-radius:19px;border:1px solid rgba(0,0,0,.08);
 background:#2f6cf6;color:#fff;box-shadow:0 8px 24px rgba(47,108,246,.35)}
.annav.on{display:flex}
#lb.on ~ .annav{display:none}
.annav button{width:30px;height:30px;padding:0;border:0;border-radius:15px;background:transparent;
 color:#fff;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;font-family:inherit}
.annav button:hover:not(:disabled){background:rgba(255,255,255,.18)}
.annav button:disabled{opacity:.45;cursor:default}
.annav button svg{width:16px;height:16px;display:block;pointer-events:none}
.annav .annum{width:auto;min-width:46px;height:30px;padding:0 6px;border-radius:15px;text-align:center;font-size:12px;line-height:1;
 color:#eaf0ff;font-variant-numeric:tabular-nums;user-select:none;white-space:nowrap;cursor:pointer}
.annav .annum:hover{background:rgba(255,255,255,.16)}
.annav .annum u{text-decoration:underline;text-decoration-skip-ink:none;text-underline-offset:2px}
.annav .annum .anslash{opacity:.75}
#lb #aexp.off{opacity:.4;cursor:default}
#lb #aclear.off{opacity:.35;cursor:default}
#lb #aclearc.off,#lb #aall.off{opacity:.35;cursor:default}
#lb #acur.off{opacity:.35;cursor:default}
#lb .alllab{font-size:12px;margin-left:7px;white-space:nowrap}
.abox{min-width:300px;padding:16px 18px;border-radius:12px;background:var(--lb-fill);
 border:1px solid var(--lb-line);box-shadow:0 18px 50px rgba(0,0,0,.55);text-align:center}
.amsg{margin:0 0 12px;color:#e9ecf2;font-size:13px;line-height:1.6}
.amsg span{color:#ffb454}
.arow{display:flex;gap:8px;justify-content:center}
.arow button{height:30px;padding:0 14px;border-radius:6px;font-size:12.5px;cursor:pointer;
 border:1px solid var(--lb-line);background:var(--lb-ctl);color:#eef0f4}
.arow button:hover{background:var(--lb-hover)}
.arow button[data-act=export],.arow button[data-act=clear]{background:#2f6cf6;border-color:#2f6cf6;color:#fff}
/* 提示条放在 #lb 之外：原来它在灯箱内部，关灯箱时 #lb{display:none} 会把它一起藏掉，
   于是“已恢复批注”“导出成功”这类提示永远看不见。 */
.toast{position:fixed;z-index:1200;left:50%;bottom:78px;transform:translateX(-50%);
 display:none;padding:7px 14px;border-radius:16px;background:rgba(16,18,23,.92);color:#eef0f4;
 border:1px solid rgba(255,255,255,.16);
 font-size:12.5px;box-shadow:0 6px 20px rgba(0,0,0,.35);pointer-events:none}
.toast.on{display:block}
.shotbox{position:relative;display:block}
.shotbox .thanno{position:absolute;left:0;top:0;pointer-events:none}
/* 当前带批注图片：常驻蓝色高亮框，用伪元素，不改图片本身的 hasann 边框 */
.shotbox::after{content:'';position:absolute;inset:0;z-index:4;border-radius:5px;
 border:3px solid #2f6cf6;box-shadow:0 0 0 3px rgba(47,108,246,.2),0 0 20px rgba(47,108,246,.45);
 opacity:0;transition:opacity .18s ease;pointer-events:none}
.shot.anncur .shotbox::after{opacity:1}

.shot .badge{position:absolute;right:5px;top:5px;z-index:3;display:none;min-width:16px;height:16px;
 padding:0 4px;border-radius:8px;background:#f0a020;color:#3b2600;font-size:10px;line-height:16px;
 text-align:center;font-style:normal;font-weight:600;box-shadow:0 1px 4px rgba(0,0,0,.2)}
.shot.hasann .badge{display:block}
.shot.hasann img{border-color:#f0a020;box-shadow:0 0 0 2px rgba(240,160,32,.35)}
.shots{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.shot{margin:0}
.shot img{display:block;width:100%;border:1px solid #e8eaef;border-radius:5px;
 cursor:zoom-in;background:#fff}
.shot figcaption{margin-top:5px;text-align:center;font-size:11px;color:#a8adb8;
 overflow-wrap:anywhere}
.shot figcaption .cl{color:#c82828}
.shot figcaption .cr{color:#1a8b4a}
.shot figcaption .ar{color:#b9bec7}
.miss{display:flex;align-items:center;justify-content:center;
 color:#c2c7d0;font-size:12px;border:1px dashed #e8eaef;border-radius:5px}
.none{color:#8f959e;font-size:13px}
.files .dir,.fl .dir{color:#a8adb8}
.fl{display:inline-block;white-space:nowrap;word-break:break-all}
.fhead{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);
 align-items:baseline;gap:7px;margin:14px 0 10px;
 padding-top:18px;border-top:1px solid #f0f1f4;font-size:12.5px}
.fhead>.fl{white-space:normal;overflow-wrap:anywhere}
.fhead>.fl:last-child{justify-self:end;text-align:right}
.fhead .dir{color:#a8adb8}
.fhead b{font-weight:600;color:#1d2129;word-break:break-all}
.fhead .to{color:#c2c7d0;text-align:center}
.misslist{margin-top:30px;padding-top:14px;border-top:1px solid #e8eaef;
 font-size:12px;color:#8f959e;line-height:2}
.misslist b{font-weight:500;color:#4e5969;word-break:break-all}
.misslist .mi{padding-left:14px;word-break:break-all}
.misslist .mi .dir{color:#a8adb8}
.misslist .mi b{font-weight:500;color:#3d4249}
#lb{position:fixed;inset:0;z-index:999;display:none;background:rgba(15,17,21,.92);
 /* 灯箱统一表面：面板底色/描边、控件底色、悬停底色，四处数值只在这里改 */
 --lb-fill:rgba(16,18,23,.88);--lb-line:rgba(255,255,255,.16);
 --lb-ctl:rgba(255,255,255,.08);--lb-hover:rgba(255,255,255,.16)}
#lb.on{display:block}
#lb .stage{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
 overflow:hidden;touch-action:none;-ms-touch-action:none}
#lb .stage img{border-radius:4px;background:#fff;box-shadow:0 16px 60px rgba(0,0,0,.55);
 will-change:transform;user-select:none;-webkit-user-drag:none;cursor:default;
 touch-action:none;-ms-touch-action:none}
#lb .cap{position:absolute;left:50%;bottom:18px;transform:translateX(-50%);z-index:5;
 max-width:calc(100% - 150px);padding:6px 14px;border-radius:18px;text-align:center;
 background:var(--lb-fill);border:1px solid var(--lb-line);color:#eef0f4;font-size:12px;line-height:1.45;
 pointer-events:none;overflow-wrap:anywhere;box-shadow:0 2px 12px rgba(0,0,0,.3)}
#lb .grp{color:#aab1bd;font-size:11px}
/* 灯箱底部：上一条/下一条对比结果，仅在结果多于一条时显示 */
#lb .rnav{position:absolute;z-index:5;left:50%;bottom:56px;transform:translateX(-50%);
 display:none;align-items:center;gap:5px;padding:4px 6px;border-radius:11px;
 background:var(--lb-fill);border:1px solid var(--lb-line);box-shadow:0 4px 18px rgba(0,0,0,.35)}
#lb .rnav.on{display:flex}
#lb .rnav .rlab{color:#aeb5c1;font-size:11.5px;white-space:nowrap;padding:0 3px;user-select:none}
#lb .rnav .rlab b{color:#eef0f4;font-weight:600;font-variant-numeric:tabular-nums}
#lb .cap .cl{color:#ff8f83}
#lb .cap .cr{color:#63d79a}
#lb .cap .ar{color:#aab1bd}
.cap b{color:#fff;font-weight:500}
#lb .nav{position:absolute;z-index:3;top:50%;transform:translateY(-50%);width:44px;height:44px;
 border:1px solid var(--lb-line);border-radius:50%;background:var(--lb-fill);color:#fff;
 font-size:22px;line-height:1;cursor:pointer;opacity:.95;
 box-shadow:0 2px 10px rgba(0,0,0,.28);transition:background .12s,opacity .12s}
#lb .nav:hover{background:var(--lb-fill);border-color:rgba(255,255,255,.32);opacity:1}
#lb .x{position:absolute;z-index:4;top:14px;right:16px;width:34px;height:34px;
  border:1px solid var(--lb-line);border-radius:50%;background:var(--lb-fill);color:#fff;
  font-size:16px;line-height:1;cursor:pointer;opacity:.95;
  box-shadow:0 2px 10px rgba(0,0,0,.28);transition:background .12s,opacity .12s}
#lb .x:hover{background:var(--lb-fill);border-color:rgba(255,255,255,.32);opacity:1}
#lb .nav.prev{left:16px}
#lb .nav.next{right:16px}
"""

LIGHTBOX = r"""<div id='lb' role='dialog' aria-modal='true' aria-label='图片预览' tabindex='-1'>
  <div class='stage'><img alt='' draggable='false'><canvas class='anno'></canvas></div>
  <button class='nav prev' aria-label='上一张'>‹</button>
  <button class='nav next' aria-label='下一张'>›</button>
  <button class='x' type='button' title='关闭（Esc / X）' aria-label='关闭'>✕</button>

  <div class='bar'>
    <button class='tb gb shapes' type='button' title='形状：方框（R）/ 圆（E）/ 箭头（A）/ 铅笔（D）' aria-label='形状'>
      <span class='ic'></span><i>▾</i></button>
    <button class='tb gb textg' type='button' title='文字批注（T）' aria-label='文字'>
      <svg viewBox='0 0 20 20'><path d='M5 4.6h10M10 4.6v11M7.6 15.6h4.8' stroke='currentColor' stroke-width='1.8' fill='none'/></svg>
      <i>▾</i></button>
    <span class='sep'></span>
    <button class='tb' id='aclear' type='button' title='删除选中的批注（Delete）' aria-label='删除选中'>
      <svg viewBox='0 0 20 20'><path d='M4 6.2h12' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M8 6.2V4.5h4v1.7' stroke='currentColor' stroke-width='1.4' fill='none'/><path d='M5.8 6.2l.7 9.5h7l.7-9.5' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M8.6 9.1v4.4M11.4 9.1v4.4' stroke='currentColor' stroke-width='1.2' fill='none'/></svg></button>
    <button class='tb caret' id='aclearc' type='button' title='更多删除选项' aria-label='删除选项'>
      <svg viewBox='0 0 20 20'><path d='M6.5 8l3.5 3.6L13.5 8' stroke='currentColor' stroke-width='1.6' fill='none'/></svg></button>
    <button class='tb' id='aexp' type='button' title='导出带批注的报告' aria-label='导出'>
      <svg viewBox='0 0 20 20'><path d='M10 3.4v9.2' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M6.2 9.2l3.8 3.8 3.8-3.8' stroke='currentColor' stroke-width='1.6' fill='none'/><path d='M4 15.4h12' stroke='currentColor' stroke-width='1.6' fill='none'/></svg></button>
  </div>

  <div class='fly sfly'>
    <button class='tb sh' type='button' data-shape='rect' title='方框（R）' aria-label='方框'>
      <svg viewBox='0 0 20 20'><rect x='2.5' y='4.6' width='15' height='10.8' rx='1.4' fill='none' stroke='currentColor' stroke-width='1.7'/></svg></button>
    <button class='tb sh' type='button' data-shape='ellipse' title='圆（E）' aria-label='圆'>
      <svg viewBox='0 0 20 20'><ellipse cx='10' cy='10' rx='7.2' ry='7.2' fill='none' stroke='currentColor' stroke-width='1.7'/></svg></button>
    <button class='tb sh' type='button' data-shape='arrow' title='箭头（A）' aria-label='箭头'>
      <svg viewBox='0 0 20 20'><path d='M3 16.5L16.2 5.2' stroke='currentColor' stroke-width='1.8' fill='none'/><path d='M16.6 4.2l-.9 4.6-4.6-.9z' fill='none' stroke='currentColor' stroke-width='1.4'/></svg></button>
    <button class='tb sh' type='button' data-shape='path' title='铅笔（D）' aria-label='铅笔'>
      <svg viewBox='0 0 20 20'><path d='M3.2 16.8l1.1-4.1 8.9-8.9 3 3-8.9 8.9z' fill='none' stroke='currentColor' stroke-width='1.6'/><path d='M12.4 5l2.6 2.6' stroke='currentColor' stroke-width='1.4' fill='none'/></svg></button>
    <span class='sep'></span>
    <label class='fg'>线宽<input class='num' type='number' id='alw' min='1' max='60' step='1' value='3'></label>
    <span class='sep'></span>
    <span class='fg'>线色</span><span class='sws' data-role='lc'></span>
    <button class='cw' type='button' data-role='lc' title='自定义线色'><span class='dr'></span></button>
  </div>

  <div class='fly efly'>
    <button class='tb' id='acur' type='button' title='删除本页所有批注' aria-label='删除本页批注'>
      <svg viewBox='0 0 20 20'><rect x='3' y='4' width='14' height='12' rx='1.6' fill='none' stroke='currentColor' stroke-width='1.5'/><path d='M3 7.6h14' stroke='currentColor' stroke-width='1.3' fill='none'/><path d='M6.6 11.2h6.8M6.6 13.6h4.2' stroke='currentColor' stroke-width='1.1' fill='none'/></svg>
      <span class='alllab'>删除本页所有批注</span></button>
    <button class='tb allclr' id='aall' type='button' title='删除全部页面的批注' aria-label='删除全部批注'>
      <svg viewBox='0 0 20 20'><path d='M3.4 12.9l6.4-6.4 4.2 4.2-6.4 6.4z' fill='none' stroke='currentColor' stroke-width='1.5'/><path d='M7.2 6.1l1.7-1.7 4.2 4.2-1.7 1.7' fill='none' stroke='currentColor' stroke-width='1.5'/><path d='M12.2 14.6h4.4M12.2 17h4.4' stroke='currentColor' stroke-width='1.2' fill='none'/><path d='M2.6 17h5.2' stroke='currentColor' stroke-width='1.2' fill='none'/></svg>
      <span class='alllab'>删除全部批注</span></button>
  </div>
  <div class='fly tfly'>
    <label class='fg'>字高<input class='num' type='number' id='afs' min='8' max='160' step='1' value='20'></label>
    <span class='sep'></span>
    <span class='fg'>字色</span><span class='sws' data-role='tc'></span>
    <button class='cw' type='button' data-role='tc' title='自定义字色'><span class='dr'></span></button>
    <span class='sep'></span>
    <span class='fg'>底色</span><span class='sws' data-role='bc'></span>
    <button class='cw' type='button' data-role='bc' title='自定义底色'><span class='dr'></span></button>
    <label class='fg'>透明<input class='rng' type='range' id='aba' min='0' max='1' step='0.05' value='0.5'><i id='abav'>50%</i></label>
  </div>

  <div class='wheel'>
    <canvas width='150' height='150'></canvas>
    <div class='wbot'><span class='prev-c'></span><input type='range' id='wv' min='0' max='100' value='100'><button class='wok' type='button'>确定</button></div>
  </div>

  <input class='txtin' type='text' placeholder='输入文字，Enter 确定'>
  <div class='cf'><div class='abox'>
    <p class='amsg'></p>
    <div class='arow'>
      <button type='button' data-act='clear'>删除</button>
      <button type='button' data-act='cancel'>取消</button>
    </div>
  </div></div>
  <div class='rnav' aria-label='对比结果导航'>
    <button class='tb' id='gprev' type='button' title='上一条对比（↑）' aria-label='上一条对比'>
      <svg viewBox='0 0 20 20'><path d='M5 12.5L10 7.5l5 5' stroke='currentColor' stroke-width='1.9' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
    <span class='rlab'>结果 <b id='gnum'>1 / 1</b></span>
    <button class='tb' id='gnext' type='button' title='下一条对比（↓）' aria-label='下一条对比'>
      <svg viewBox='0 0 20 20'><path d='M5 7.5L10 12.5l5-5' stroke='currentColor' stroke-width='1.9' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
  </div>
  <div class='cap'></div>
</div>

<div class='toast' role='status' aria-live='polite'></div>

<button class='fab' id='fabexp' type='button' title='导出带批注的报告'>导出报告</button>
<div class='annav' id='annav' role='group' aria-label='带批注图片导航'>
  <button type='button' id='annprev' title='上一张带批注图片' aria-label='上一张带批注图片'>
    <svg viewBox='0 0 20 20'><path d='M12.5 4.5L7 10l5.5 5.5' stroke='currentColor' stroke-width='2' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
  <button class='annum' id='annnum' type='button' title='回到当前带批注图片' aria-label='回到当前带批注图片'>
    <u class='annsum'><span id='anncur'>0</span><span class='anslash'> / </span><span id='anntot'>0</span></u>
  </button>
  <button type='button' id='annnext' title='下一张带批注图片' aria-label='下一张带批注图片'>
    <svg viewBox='0 0 20 20'><path d='M7.5 4.5L13 10l-5.5 5.5' stroke='currentColor' stroke-width='2' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg></button>
</div>

<script>
(function () {
  var lb = document.getElementById('lb'),
      stage = lb.querySelector('.stage'),
      big = stage.querySelector('img'),
      cvs = stage.querySelector('canvas.anno'),
      ctx = cvs.getContext('2d'),
      cap = lb.querySelector('.cap'),
      prev = lb.querySelector('.nav.prev'),
      next = lb.querySelector('.nav.next'),
      xbtn = lb.querySelector('.x'),
      bar = lb.querySelector('.bar'),
      sfly = lb.querySelector('.sfly'), efly = lb.querySelector('.efly'),
      tfly = lb.querySelector('.tfly'),
      wheel = lb.querySelector('.wheel'),
      wcvs = wheel.querySelector('canvas'),
      wctx = wcvs.getContext('2d'),
      txt = lb.querySelector('.txtin'),
      cf = lb.querySelector('.cf'),
      aexp = lb.querySelector('#aexp'), fab = document.querySelector('#fabexp'),
      toastEl = document.querySelector('.toast'),
      gnav = lb.querySelector('.rnav'), gnum = lb.querySelector('#gnum'),
      gprev = lb.querySelector('#gprev'), gnext = lb.querySelector('#gnext'),
      annav = document.querySelector('#annav'), annnum = document.querySelector('#annnum'),
      anncur = document.querySelector('#anncur'), anntot = document.querySelector('#anntot'),
      annprev = document.querySelector('#annprev'), annnext = document.querySelector('#annnext'),
      shapeIc = bar.querySelector('.gb.shapes .ic'),
      gbShapes = bar.querySelector('.gb.shapes'),
      gbText = bar.querySelector('.gb.textg'),
      list = [], idx = 0,
      fitW = 0, fitH = 0,        // 1 倍时图片的显示尺寸
      scale = 1, tx = 0, ty = 0, // 缩放倍数，以及相对居中的位移
      u = 0.5, v = 0.5,          // 视野中心落在图片上的归一化坐标
      groups = [], opened = null, gidx = 0,
      drag = null, moved = false,
      mode = null,               // pan / move / resize / draw
      d0 = null,                 // 当前拖拽的起始信息
      tool = null, shape = 'rect', sel = null, draft = null, cur = null, lastDrop = null, dblGuard = 0,
      pending = '',             // 正在输入的文字（由 Canvas 实时绘制，保证所见即所得）
      editing = null,           // 正在编辑的已落盘文字批注（null=新建文字）
      editSaved = null,         // 编辑前工具默认的字号/颜色，结束编辑后还原
      clipAnno = null,          // Ctrl+C 复制的批注（深拷贝，可跨页/跨图粘贴）
      pasteN = 0,               // 连续粘贴的偏移步数，避免叠在一处
      lw = 3, fs = 20, lc = '#e8352e', tc = '#e8352e', bc = '#ffffff', ba = 0.5,
      ANNOS = {}, wheelRole = null, wheelHue = 0, wheelSat = 0, wheelVal = 100,
      DRAFT_FAIL = false;
  var POINTER_BUSY = false;   // 触屏/手写笔手势进行中：屏蔽随后合成的兼容鼠标事件，避免画两遍

  // 页面可在引入本灯箱之前设置这几个全局量，换成自己的文案与保存动作：
  //   LB_FAB / LB_EXPORT_TIP —— 右下角按钮与导出按钮的文案；
  //   LB_HINT —— 缩略图的悬停提示；
  //   LB_DRAFT_KEY —— 本地草稿的键（默认按页面路径，报告地址带随机令牌时需要固定键）；
  //   LB_SAVE —— 用页面自己的方式保存批注（如写回 PDF），返回 Promise<boolean>。
  var FAB_LABEL = window.LB_FAB || '导出报告',
      EXPORT_TIP = window.LB_EXPORT_TIP || '导出带批注的报告',
      HINT = window.LB_HINT || '点击放大；灯箱内滚轮缩放，← → 换图，↑ ↓ 换结果，Enter 批注，双击文字改字，Ctrl+C / Ctrl+V 复制粘贴批注，Shift 画正圆/正方/直线，Esc / X 关闭';

  var PENDING_ALL = false;    // 确认框是否用于“删除全部”
  var PENDING_CUR = false;    // 确认框是否用于“删除本页全部”
  var REF = 1000,              // 线宽/字高以“1000 px 宽的图”为基准，换尺寸等比缩放
      MIN = 1, MAX = 6,
      SHAPES = {
        rect: "<svg viewBox='0 0 20 20'><rect x='2.5' y='4.6' width='15' height='10.8' rx='1.4' fill='none' stroke='currentColor' stroke-width='1.7'/></svg>",
        ellipse: "<svg viewBox='0 0 20 20'><ellipse cx='10' cy='10' rx='7.2' ry='7.2' fill='none' stroke='currentColor' stroke-width='1.7'/></svg>",
        path: "<svg viewBox='0 0 20 20'><path d='M3.2 16.8l1.1-4.1 8.9-8.9 3 3-8.9 8.9z' fill='none' stroke='currentColor' stroke-width='1.6'/></svg>",
        arrow: "<svg viewBox='0 0 20 20'><path d='M3 16.5L16.2 5.2' stroke='currentColor' stroke-width='1.8' fill='none'/><path d='M16.6 4.2l-.9 4.6-4.6-.9z' fill='none' stroke='currentColor' stroke-width='1.4'/></svg>"
      },
      PRESET = {
        lc: ['#e8352e', '#ff8a00', '#ffd400', '#2f6cf6', '#1a8b4a'],
        tc: ['#e8352e', '#ff8a00', '#ffd400', '#2f6cf6', '#1a8b4a'],
        bc: ['#12141a', '#ffffff', '#ffe08a', '#ffc9c4', '#c8e8d4']
      };

  function sanitizeAnnos(src) {
    // 数据可能来自手工拼的 JSON 或旧版草稿：只保留“图片 id → 批注数组”，
    // 避免 countAnnos() 对非数组元素取 .length 得到 NaN，导出按钮被错误点亮。
    var out = {};
    if (!src || typeof src !== 'object') { return out; }
    Object.keys(src).forEach(function (k) {
      var arr = src[k];
      if (!Array.isArray(arr)) { return; }
      var keep = arr.filter(function (it) { return it && typeof it === 'object'; });
      if (keep.length) { out[k] = keep; }
    });
    return out;
  }

  var STORE_T = 0;                            // 内嵌批注的导出时间（旧版文件没有）
  try {
    var raw = document.getElementById('anno-store');
    if (raw) {
      var o = JSON.parse(raw.textContent || '{}');
      if (o && o.items) { ANNOS = sanitizeAnnos(o.items); }
      if (o && typeof o.t === 'number') { STORE_T = o.t; }
    }
  } catch (e) { ANNOS = {}; }

  /* ------------------------------------------------ 本机草稿（localStorage） */
  var LS_KEY = window.LB_DRAFT_KEY || ('diffpdf.annos.v1:' + location.pathname),
      LS_SIG = (function () {
        // 签名必须能区分不同报告：只拼 img id（ia-f0-pg0 这类纯序号）的话，
        // 任何报告的签名都一样，重新生成同名报告后旧草稿会贴到新报告上。
        var ids = [];
        Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (i) { ids.push(i.id); });
        return [document.title || '', ids.length, ids[0] || '', ids[ids.length - 1] || ''].join('#');
      })(),
      DRAFT_JSON = JSON.stringify(ANNOS),
      DRAFT_TIMER = 0,
      RESTORED = 0;
  function draftJSON() {
    return JSON.stringify({ sig: LS_SIG, items: ANNOS });
  }
  function saveDraft() {
    var cur = draftJSON();
    if (cur === DRAFT_JSON) { return; }
    try {
      window.localStorage.setItem(LS_KEY, JSON.stringify({ v: 1, t: Date.now(), sig: LS_SIG, items: ANNOS }));
      DRAFT_JSON = cur;
    } catch (e) {
      if (!DRAFT_FAIL) {          // 容量满 / 无痕模式：提示一次，别让用户以为存上了
        DRAFT_FAIL = true;
        setTimeout(function () { flash('本地草稿保存失败（存储已满或隐私模式）'); }, 0);
      }
    }
  }
  function queueDraft() {
    if (DRAFT_TIMER) { clearTimeout(DRAFT_TIMER); }
    DRAFT_TIMER = setTimeout(function () { DRAFT_TIMER = 0; saveDraft(); }, 250);
  }
  // 关标签/切后台时立刻落盘，不再丢最后 250ms 的改动
  window.addEventListener('pagehide', function () {
    if (DRAFT_TIMER) { clearTimeout(DRAFT_TIMER); DRAFT_TIMER = 0; }
    saveDraft();
  });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') {
      if (DRAFT_TIMER) { clearTimeout(DRAFT_TIMER); DRAFT_TIMER = 0; }
      saveDraft();
    }
  });
  DRAFT_JSON = draftJSON();
  var SAVED_JSON = JSON.stringify(ANNOS);   // 已导出/已恢复的批注快照（关页面前比较用）
  try {
    var d = JSON.parse(window.localStorage.getItem(LS_KEY) || 'null');
    // 内嵌批注（导出的 -annotated.html）优先于浏览器草稿：原来只要 sig 匹配就无条件
    // 用草稿覆盖，重开导出件时会被更旧的草稿（甚至空草稿）抹掉批注。
    // 但如果草稿确实比内嵌内容更新（例如改完导出件没导出就关页），仍然恢复它。
    if (d && d.sig === LS_SIG && d.items) {
      var stored = sanitizeAnnos(d.items);
      if (Object.keys(stored).length) {
        var draftNewer = (d.t || 0) > STORE_T && STORE_T > 0;
        if (!Object.keys(ANNOS).length || draftNewer) {
          ANNOS = stored;
          RESTORED = countAnnos();
        }
      }
    }
  } catch (e2) { /* 忽略损坏的草稿 */ }
  SAVED_JSON = JSON.stringify(ANNOS);       // 恢复草稿不算“未导出改动”

  /* ------------------------------------------------ 颜色工具 */
  function hsv2rgb(h, s, v) {
    var c = v * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = v - c;
    var r = 0, g = 0, b = 0;
    if (h < 60) { r = c; g = x; } else if (h < 120) { r = x; g = c; }
    else if (h < 180) { g = c; b = x; } else if (h < 240) { g = x; b = c; }
    else if (h < 300) { r = x; b = c; } else { r = c; b = x; }
    function f(n) { return ('0' + Math.round((n + m) * 255).toString(16)).slice(-2); }
    return '#' + f(r) + f(g) + f(b);
  }
  function drawWheel() {
    var n = 150, img = wctx.createImageData(n, n), d = img.data;
    for (var y = 0; y < n; y++) {
      for (var x = 0; x < n; x++) {
        var dx = x - n / 2, dy = y - n / 2, r = Math.sqrt(dx * dx + dy * dy), i = (y * n + x) * 4;
        if (r > n / 2 - 1) { d[i + 3] = 0; continue; }
        var h = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360, s = Math.min(1, r / (n / 2 - 1));
        var c = hsv2rgb(h, s, wheelVal / 100), rgb = [1, 3, 5].map(function (k) { return parseInt(c.substr(k, 2), 16); });
        d[i] = rgb[0]; d[i + 1] = rgb[1]; d[i + 2] = rgb[2]; d[i + 3] = 255;
      }
    }
    wctx.putImageData(img, 0, 0);
  }
  function openWheel(role, btn) {
    wheelRole = role;
    wheel.classList.add('on');
    drawWheel();
    // 在「自定义」按钮旁边弹出，而不是屏幕正中央
    var lbx = lb.getBoundingClientRect(), wr = wheel.getBoundingClientRect(), br = btn.getBoundingClientRect();
    var left = br.left - lbx.left + br.width / 2 - wr.width / 2;
    left = Math.max(12, Math.min(lbx.width - wr.width - 12, left));
    var top = br.bottom - lbx.top + 8;
    if (top + wr.height > lbx.height - 12) { top = br.top - lbx.top - wr.height - 8; }
    wheel.style.transform = 'none';
    wheel.style.left = Math.round(left) + 'px';
    wheel.style.top = Math.round(Math.max(12, top)) + 'px';
    var sv = wheel.querySelector('#wv'); if (sv) { sv.value = wheelVal; }
    wheel.querySelector('.prev-c').style.background = { lc: lc, tc: tc, bc: bc }[role];
  }
  function applyWheelColor() {
    var c = hsv2rgb(wheelHue, wheelSat, wheelVal / 100);
    if (wheelRole === 'lc') { lc = c; } else if (wheelRole === 'tc') { tc = c; } else { bc = c; }
    wheel.querySelector('.prev-c').style.background = c;
    syncSwatches();
    applyToSel(wheelRole, c);
  }

  /* ------------------------------------------------ 颜色块 */
  function buildSwatches() {
    Array.prototype.forEach.call(lb.querySelectorAll('.sws'), function (box) {
      var role = box.getAttribute('data-role');
      box.innerHTML = '';
      PRESET[role].forEach(function (c) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'sw'; b.style.background = c;
        b.setAttribute('data-color', c);
        b.addEventListener('click', function (e) {
          e.stopPropagation();
          if (role === 'lc') { lc = c; } else if (role === 'tc') { tc = c; } else { bc = c; }
          syncSwatches();
          applyToSel(role, c);
        });
        box.appendChild(b);
      });
    });
    syncSwatches();
  }
  function applyToSel(role, c) {
    syncPending();
    if (!sel) { return; }
    if (role === 'lc') { sel.color = c; }
    else if (role === 'tc' && sel.t === 'text') { sel.color = c; }
    else if (role === 'bc' && sel.t === 'text') { sel.bg = c; }
    paint(); paintThumbs();
  }
  function syncSwatches() {
    Array.prototype.forEach.call(lb.querySelectorAll('.sws'), function (box) {
      var role = box.getAttribute('data-role'), cur = { lc: lc, tc: tc, bc: bc }[role].toLowerCase();
      Array.prototype.forEach.call(box.children, function (b) {
        b.classList.toggle('act', (b.getAttribute('data-color') || '').toLowerCase() === cur);
      });
      var hit = PRESET[role].some(function (c) { return c.toLowerCase() === cur; });
      Array.prototype.forEach.call(lb.querySelectorAll('.cw'), function (b) {
        if (b.getAttribute('data-role') !== role) { return; }
        b.classList.toggle('act', !hit);
        var dr = b.querySelector('.dr');
        if (dr) {
          dr.style.background = hit
            ? 'conic-gradient(#e8352e,#f0a020,#e8c93a,#3fa844,#2aa7c4,#2f6cf6,#8a4bd6,#e8352e)'
            : cur;
        }
      });
    });
  }

  /* ------------------------------------------------ 几何换算：以图片实际位置为准 */
  function imgBox() {
    var r = big.getBoundingClientRect(), s = stage.getBoundingClientRect();
    return { x: r.left - s.left, y: r.top - s.top, w: r.width || 1, h: r.height || 1 };
  }
  function toS(nx, ny) {
    var b = imgBox();
    return { x: b.x + nx * b.w, y: b.y + ny * b.h };
  }
  function toN(px, py) {
    var b = imgBox();
    return { x: (px - b.x) / b.w, y: (py - b.y) / b.h };
  }
  function clamp01(n) {
    return { x: Math.min(1, Math.max(0, n.x)), y: Math.min(1, Math.max(0, n.y)) };
  }
  // Shift 约束：方框 / 圆按屏幕像素取正（正方形、正圆），以按下点为锚点
  function snapSquare(it, n, b) {
    var sx = it.x0 * b.w, sy = it.y0 * b.h;
    var dx = n.x * b.w - sx, dy = n.y * b.h - sy;
    var s = Math.max(Math.abs(dx), Math.abs(dy));
    var limX = dx < 0 ? sx : b.w - sx;        // 别把方框拉出画面
    var limY = dy < 0 ? sy : b.h - sy;
    s = Math.max(0, Math.min(s, limX, limY));
    return { x: it.x0 + (dx < 0 ? -s : s) / b.w,
             y: it.y0 + (dy < 0 ? -s : s) / b.h };
  }
  // Shift 约束：铅笔从锚点出发，吸附到 0° / 45° / 90° … 的直线（屏幕像素角度）
  function snapRay(ax, ay, n, b) {
    var sx = ax * b.w, sy = ay * b.h;
    var dx = n.x * b.w - sx, dy = n.y * b.h - sy;
    var step = Math.PI / 4;
    var a = Math.round(Math.atan2(dy, dx) / step) * step;
    var ux = Math.cos(a), uy = Math.sin(a);
    var L = Math.max(0, dx * ux + dy * uy);   // 投影长度：斜向拖动不会突然变长
    var lim = Infinity;
    if (ux > 1e-9) { lim = Math.min(lim, (b.w - sx) / ux); }
    else if (ux < -1e-9) { lim = Math.min(lim, -sx / ux); }
    if (uy > 1e-9) { lim = Math.min(lim, (b.h - sy) / uy); }
    else if (uy < -1e-9) { lim = Math.min(lim, -sy / uy); }
    L = Math.min(L, Math.max(0, lim));
    return { x: (sx + L * ux) / b.w, y: (sy + L * uy) / b.h };
  }
  function fitCanvas() {
    var W = stage.clientWidth, H = stage.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cvs.width !== Math.round(W * dpr) || cvs.height !== Math.round(H * dpr)) {
      cvs.width = Math.round(W * dpr);
      cvs.height = Math.round(H * dpr);
      cvs.style.width = W + 'px';
      cvs.style.height = H + 'px';
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { W: W, H: H };
  }
  function roundRect(g, x, y, w, h, r) {
    g.beginPath();
    g.moveTo(x + r, y);
    g.lineTo(x + w - r, y); g.quadraticCurveTo(x + w, y, x + w, y + r);
    g.lineTo(x + w, y + h - r); g.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    g.lineTo(x + r, y + h); g.quadraticCurveTo(x, y + h, x, y + h - r);
    g.lineTo(x, y + r); g.quadraticCurveTo(x, y, x + r, y);
    g.closePath();
  }

  /* ------------------------------------------------ 绘制一条批注 */
  function textPad(it, W) {
    var f = Math.max(5, it.fs * W / REF);
    return { f: f, pad: Math.max(3, f * 0.24), tw: 0 };
  }
  var INK_CACHE = {};
  function inkOf(it, W) {
    var f = Math.max(5, it.fs * W / REF), txt = it.text || '';
    var key = txt + '|' + Math.round(f * 10) + '|' + Math.round(it.fs * W / REF * 10);
    if (INK_CACHE[key]) { return INK_CACHE[key]; }
    // 缓存以“文字+字号”为键，没有上限会随输入无限增长；超过 200 条就整体清掉
    if (Object.keys(INK_CACHE).length > 200) { INK_CACHE = {}; }
    var cw = Math.min(3000, Math.ceil(Math.max(1, measure(txt, f))) + 30), ch = Math.ceil(f * 2.6) + 20;
    var oc = document.createElement('canvas'); oc.width = cw; oc.height = ch;
    var o = oc.getContext('2d');
    o.font = '600 ' + f.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    o.textBaseline = 'top'; o.fillStyle = '#000'; o.fillText(txt, 12, 1);
    var data = o.getImageData(0, 0, cw, ch).data;
    var y0 = -1, y1 = -1, x0 = -1, x1 = -1;
    for (var y = 0; y < ch; y++) {
      for (var x = 0; x < cw; x++) {
        if (data[(y * cw + x) * 4 + 3] > 8) {
          if (y0 < 0) { y0 = y; }
          y1 = y;
          if (x0 < 0 || x < x0) { x0 = x; }
          if (x > x1) { x1 = x; }
        }
      }
    }
    var r;
    if (y0 < 0) { r = { top: 1, bot: 1 + f, left: 12, right: 12, w: 0, h: f }; }
    else { r = { top: y0 - 1, bot: y1 + 1 - 1, left: x0 - 12, right: x1 + 1 - 12, w: x1 - x0 + 1, h: y1 - y0 + 1 }; }
    INK_CACHE[key] = r;
    return r;
  }
  function textMetrics(g, it, W) {
    var m = textPad(it, W);
    g.font = '600 ' + m.f.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    m.tw = g.measureText(it.text || '').width;
    return m;
  }
  function bbPx(g, it, W, H) {          // 批注包围盒（像素）
    if (it.t === 'path') {
      var pts = it.pts || [], x0 = 1, x1 = 0, y0 = 1, y1 = 0;
      pts.forEach(function (p) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); });
      return { x: x0 * W, y: y0 * H, w: Math.max((x1 - x0) * W, 1), h: Math.max((y1 - y0) * H, 1) };
    }
    if (it.t === 'text') {
      var m = textMetrics(g, it, W), ink = inkOf(it, W);
      var pd = Math.max(2, m.f * 0.22);
      return { x: it.x0 * W + ink.left - pd, y: it.y0 * H + ink.top - pd,
               w: ink.w + pd * 2, h: Math.max(4, ink.h) + pd * 2 };
    }
    return { x: Math.min(it.x0, it.x1) * W, y: Math.min(it.y0, it.y1) * H,
             w: Math.max(Math.abs(it.x1 - it.x0) * W, 1), h: Math.max(Math.abs(it.y1 - it.y0) * H, 1) };
  }
  function drawItem(g, it, W, H) {
    var k = W / REF;
    var ax = it.x0 * W, ay = it.y0 * H, bx = it.x1 * W, by = it.y1 * H;
    g.lineCap = 'round'; g.lineJoin = 'round';
    g.strokeStyle = it.color; g.lineWidth = Math.max(1, (it.lw || 7) * k);
    if (it.t === 'rect') {
      g.strokeRect(Math.min(ax, bx), Math.min(ay, by), Math.abs(bx - ax), Math.abs(by - ay));
    } else if (it.t === 'ellipse') {
      g.beginPath();
      g.ellipse((ax + bx) / 2, (ay + by) / 2, Math.max(Math.abs(bx - ax) / 2, 0.5),
                Math.max(Math.abs(by - ay) / 2, 0.5), 0, 0, Math.PI * 2);
      g.stroke();
    } else if (it.t === 'path') {
      g.beginPath();
      (it.pts || []).forEach(function (p, i) {
        var x = p[0] * W, y = p[1] * H;
        if (i) { g.lineTo(x, y); } else { g.moveTo(x, y); }
      });
      g.stroke();
    } else if (it.t === 'arrow') {
      var dx = bx - ax, dy = by - ay, len = Math.sqrt(dx * dx + dy * dy) || 1;
      var head = Math.max(7, (it.lw || 7) * k * 3.4);
      var r = Math.max(0, 1 - head / len);
      g.beginPath(); g.moveTo(ax, ay); g.lineTo(ax + dx * r, ay + dy * r); g.stroke();
      var ang = Math.atan2(dy, dx);
      g.beginPath(); g.moveTo(bx, by);
      g.lineTo(bx - head * Math.cos(ang - Math.PI / 7), by - head * Math.sin(ang - Math.PI / 7));
      g.lineTo(bx - head * Math.cos(ang + Math.PI / 7), by - head * Math.sin(ang + Math.PI / 7));
      g.closePath(); g.fillStyle = it.color; g.fill();
    } else if (it.t === 'text') {
      var m = textMetrics(g, it, W), alpha = it.bgA === undefined ? 1 : it.bgA;
      g.textBaseline = 'top';
      var ink = inkOf(it, W), pd = Math.max(2, m.f * 0.22);
      if (it.bg && alpha > 0.01) {
        g.save(); g.globalAlpha = Math.max(0, Math.min(1, alpha)); g.fillStyle = it.bg;
        roundRect(g, ax + ink.left - pd, ay + ink.top - pd, ink.w + pd * 2, Math.max(4, ink.h) + pd * 2,
                  Math.max(3, m.f * 0.16));
        g.fill(); g.restore();
      }
      g.fillStyle = it.color;
      g.fillText(it.text || '', ax, ay);
    }
  }
  /* ------------------------------------------------ 灯箱画布 */
  function paintAnno() {
    var dim = fitCanvas();
    ctx.clearRect(0, 0, dim.W, dim.H);
    if (!cur || !big.src) { return; }
    var b = imgBox();
    ctx.save(); ctx.translate(b.x, b.y);
    var items = ANNOS[cur.id] || [];
    items.forEach(function (it) {
      if (it !== editing) { drawItem(ctx, it, b.w, b.h); }   // 编辑中的那条由输入层实时画
    });
    if (draft) { drawItem(ctx, draft, b.w, b.h); }
    if (txt && txt.style.display === 'block') {
      var nx0 = parseFloat(txt.dataset.nx), ny0 = parseFloat(txt.dataset.ny);

      var ph = !pending;
      // 编辑已有文字且清空时，不画灰色占位，只留虚线输入框
      if (!editing || pending) {
        drawItem(ctx, { t: 'text', x0: nx0, y0: ny0, x1: nx0, y1: ny0,
                        text: pending || (editing ? '' : txt.getAttribute('placeholder')), fs: fs,
                        color: ph ? 'rgba(120,126,140,.9)' : tc,
                        bg: ph ? '' : bc, bgA: ba }, b.w, b.h);
      }
    }
    ctx.restore();
    if (sel) { drawSel(sel, b); }
  }
  function drawSel(it, b) {
    var g = ctx, bb = bbPx(g, it, b.w, b.h);
    g.save();
    g.strokeStyle = 'rgba(47,108,246,.95)'; g.lineWidth = 1.5; g.setLineDash([5, 4]);
    g.strokeRect(b.x + bb.x - 3, b.y + bb.y - 3, bb.w + 6, bb.h + 6);
    g.setLineDash([]);
    g.fillStyle = '#2f6cf6'; g.strokeStyle = '#fff'; g.lineWidth = 1;
    handlesOf(it, b).forEach(function (h) {
      g.beginPath(); g.rect(h.x - 4, h.y - 4, 8, 8); g.fill();
      g.strokeRect(h.x - 4, h.y - 4, 8, 8);
    });
    g.restore();
  }
  function handlesOf(it, b) {
    if (it.t === 'arrow') {
      return [{ id: 'a', x: b.x + it.x0 * b.w, y: b.y + it.y0 * b.h },
              { id: 'b', x: b.x + it.x1 * b.w, y: b.y + it.y1 * b.h }];
    }
    if (it.t === 'text') { return []; }
    var bb = bbPx(ctx, it, b.w, b.h);
    // 铅笔画的直线在某个方向跨度为 0，四角手柄会挤在一起、拖哪个都像另一个，
    // 所以这种“扁/细”的路径改成两端手柄：拖一端只动那一端，稳定不抖。
    if (it.t === 'path') {
      var pts = it.pts || [];
      // 两点路径就是一条直线（Shift 吸附画的线，或快速两笔）。这种线必须始终给两端手柄，
      // 否则拉成斜线后包围盒长宽都超过 14，会退回四角手柄改走包围盒缩放，第二次拖动就抖。
      if (pts.length === 2 || (pts.length > 1 && (bb.w < 14 || bb.h < 14))) {
        return [{ id: 'a', x: b.x + pts[0][0] * b.w, y: b.y + pts[0][1] * b.h },
                { id: 'b', x: b.x + pts[pts.length - 1][0] * b.w,
                  y: b.y + pts[pts.length - 1][1] * b.h }];
      }
    }
    return [
      { id: 'nw', x: b.x + bb.x, y: b.y + bb.y },
      { id: 'ne', x: b.x + bb.x + bb.w, y: b.y + bb.y },
      { id: 'se', x: b.x + bb.x + bb.w, y: b.y + bb.y + bb.h },
      { id: 'sw', x: b.x + bb.x, y: b.y + bb.y + bb.h }
    ];
  }
  function handleAt(n, b) {
    if (!sel) { return null; }
    var px = n.x * b.w, py = n.y * b.h, best = null, bestD = 11;
    handlesOf(sel, b).forEach(function (h) {
      var d = Math.max(Math.abs(h.x - (b.x + px)), Math.abs(h.y - (b.y + py)));
      if (d < bestD) { bestD = d; best = h.id; }
    });
    return best;
  }

  /* ------------------------------------------------ 选中与编辑 */
  function distToSeg(px, py, x1, y1, x2, y2) {
    var dx = x2 - x1, dy = y2 - y1, t = ((px - x1) * dx + (py - y1) * dy) / ((dx * dx + dy * dy) || 1);
    t = Math.max(0, Math.min(1, t));
    var qx = x1 + t * dx, qy = y1 + t * dy;
    return Math.sqrt((px - qx) * (px - qx) + (py - qy) * (py - qy));
  }
  function insideEllipse(px, py, bb) {
    var cx = bb.x + bb.w / 2, cy = bb.y + bb.h / 2;
    var rx = Math.max(bb.w / 2, 1), ry = Math.max(bb.h / 2, 1);
    return Math.pow((px - cx) / rx, 2) + Math.pow((py - cy) / ry, 2) <= 1;
  }
  function hitOne(it, n, b) {
    var px = n.x * b.w, py = n.y * b.h, tol = 8, bb = bbPx(ctx, it, b.w, b.h);
    if (it.t === 'arrow') { return distToSeg(px, py, it.x0 * b.w, it.y0 * b.h, it.x1 * b.w, it.y1 * b.h) < tol + 2; }
    if (it.t === 'path') {
      var pts = it.pts || [], best = 1e9;
      for (var i = 1; i < pts.length; i++) {
        best = Math.min(best, distToSeg(px, py, pts[i - 1][0] * b.w, pts[i - 1][1] * b.h, pts[i][0] * b.w, pts[i][1] * b.h));
      }
      return best < tol;
    }
    if (it.t === 'ellipse') { return insideEllipse(px, py, bb); }
    if (it.t === 'rect' || it.t === 'text') {
      var nb = { x: bb.x - 4, y: bb.y - 4, w: bb.w + 8, h: bb.h + 8 };
      return px >= nb.x && px <= nb.x + nb.w && py >= nb.y && py <= nb.y + nb.h;
    }
    return false;
  }
  function topHit(n) {
    var b = imgBox(), items = (cur && ANNOS[cur.id]) || [];
    for (var i = items.length - 1; i >= 0; i--) { if (hitOne(items[i], n, b)) { return items[i]; } }
    return null;
  }
  function shiftItem(it, dx, dy) {
    it.x0 += dx; it.y0 += dy; it.x1 += dx; it.y1 += dy;
    if (it.pts) { it.pts.forEach(function (p) { p[0] += dx; p[1] += dy; }); }
  }
  function boundItem(it) {                 // 不让批注被拖出画面
    var b = imgBox(), bb = bbPx(ctx, it, b.w, b.h);
    var mx = 0, my = 0;
    if (bb.x < 0) { mx = -bb.x / b.w; } else if (bb.x + bb.w > b.w) { mx = (b.w - bb.x - bb.w) / b.w; }
    if (bb.y < 0) { my = -bb.y / b.h; } else if (bb.y + bb.h > b.h) { my = (b.h - bb.y - bb.h) / b.h; }
    if (mx || my) { shiftItem(it, mx, my); }
  }
  function applyHandle(it, id, n, snap, bb0) {
    var b = imgBox(), bb = bbPx(ctx, it, b.w, b.h);
    var nx = n.x * b.w, ny = n.y * b.h;
    if (it.t === 'arrow') {
      if (id === 'a') { it.x0 = n.x; it.y0 = n.y; } else { it.x1 = n.x; it.y1 = n.y; }
      return;
    }
    // 对角取“按下瞬间”的原始包围盒（bb0），整个拖动过程中都不变。
    // 用当前包围盒重算的话，鼠标翻过对角后对角会跟着跑到鼠标这边，原点就漂了。
    var ab = bb0 || bb;
    var fx = (id === 'nw' || id === 'sw') ? ab.x + ab.w : ab.x;
    var fy = (id === 'nw' || id === 'ne') ? ab.y + ab.h : ab.y;
    var x = Math.min(fx, nx), y = Math.min(fy, ny), w = Math.abs(nx - fx), h = Math.abs(ny - fy);
    if (w < 8) { w = 8; x = (nx >= fx) ? fx : fx - 8; }
    if (h < 8) { h = 8; y = (ny >= fy) ? fy : fy - 8; }
    if (x + w > b.w) { x = b.w - w; }
    if (y + h > b.h) { y = b.h - h; }
    if (x < 0) { x = 0; }
    if (y < 0) { y = 0; }
    if (it.t === 'path') {
      var pts0 = (snap.pts || it.pts).map(function (p) { return [p[0], p[1]]; });
      if (id === 'a' || id === 'b') {
        var idx = (id === 'a') ? 0 : pts0.length - 1;
        pts0[idx] = [n.x, n.y];                 // 两端手柄：只挪被拖的那一端
      } else {
        // 缩放基准必须用按下瞬间的包围盒 ab：用当前包围盒 bb 会让映射原点每帧漂移
        var sx = w / Math.max(ab.w, 1), sy = h / Math.max(ab.h, 1);
        pts0 = pts0.map(function (p) {
          return [((p[0] * b.w - ab.x) * sx + x) / b.w,
                  ((p[1] * b.h - ab.y) * sy + y) / b.h];
        });
      }
      it.pts = pts0;
      it.x0 = pts0[0][0]; it.y0 = pts0[0][1];
      it.x1 = pts0[pts0.length - 1][0]; it.y1 = pts0[pts0.length - 1][1];
      return;
    }
    it.x0 = x / b.w; it.y0 = y / b.h;
    it.x1 = (x + w) / b.w; it.y1 = (y + h) / b.h;
  }
  function delSel() {
    if (!sel || !cur) { return false; }
    var arr = pageAnnos(), i = arr.indexOf(sel);
    if (i >= 0) { arr.splice(i, 1); }
    if (!arr.length) { delete ANNOS[cur.id]; }
    sel = null;
    paint(); paintThumbs();
    return true;
  }
  function cloneAnno(it) { return JSON.parse(JSON.stringify(it)); }
  function copySel() {
    if (!cur || !sel) { flash('请先选中要复制的批注'); return false; }
    clipAnno = cloneAnno(sel);
    pasteN = 0;
    flash('已复制批注');
    return true;
  }
  function pasteSel() {
    if (!cur) { return false; }
    if (!clipAnno) { flash('先选中一条批注，按 Ctrl+C 复制'); return false; }
    var it = cloneAnno(clipAnno);
    var b = imgBox();
    pasteN += 1;
    shiftItem(it, 12 * pasteN / b.w, 12 * pasteN / b.h);   // 每次粘贴错开一点，能看见
    boundItem(it);
    pushAnno(it);
    sel = it;
    paint(); paintThumbs();
    flash('已粘贴批注');
    return true;
  }
  function clearPage() {
    if (!pageAnnos().length) { return; }
    delete ANNOS[cur.id]; sel = null;
    paint(); paintThumbs();
    flash('已删除本页全部批注');
  }
  function clearAll() {
    if (!countAnnos()) { return; }
    ANNOS = {}; sel = null; draft = null; PENDING_ALL = false; PENDING_CUR = false;
    paint(); paintThumbs();
    flash('已删除全部批注');
  }
  // 当前页的批注数组（没有则为空数组，调用方不必再判空）
  function pageAnnos() { return cur ? (ANNOS[cur.id] || []) : []; }
  // 往当前页追加一条批注
  function pushAnno(it) { (ANNOS[cur.id] = ANNOS[cur.id] || []).push(it); }
  // 删除确认框：all = true 删全部页面，false 只删当前页
  function askDelete(all) {
    var n = all ? countAnnos() : pageAnnos().length;
    if (!n) { flash(all ? '还没有批注' : '本页没有批注'); return; }
    efly.classList.remove('on');
    PENDING_ALL = all; PENDING_CUR = !all;
    cf.querySelector('.amsg').innerHTML =
      '确定删除' + (all ? '全部页面共 ' : '本页 ') + '<span>' + n + '</span> 条批注吗？';
    cf.classList.add('on');
  }
  function countAnnos() {
    var n = 0;
    Object.keys(ANNOS || {}).forEach(function (k) {
      var v = ANNOS[k];
      if (Array.isArray(v)) { n += v.length; }
    });
    return n;
  }
  // 统一“置灰 / 恢复”一个按钮（class 与 disabled 总是同步）
  function setOff(el, off) { if (el) { el.classList.toggle('off', off); el.disabled = off; } }
  function updateExportBtns() {
    var n = countAnnos(), cnn = pageAnnos().length;
    var aclear = lb.querySelector('#aclear');
    setOff(aclear, !sel);               // 只删选中的那一条：没选中就置灰
    if (aclear) {
      aclear.title = sel ? ('删除选中的' + (sel.t === 'text' ? '文字框' : '线条') + '（Delete）')
                         : '先选中一条批注';
    }
    var acur = lb.querySelector('#acur');
    setOff(acur, cnn === 0);
    if (acur) {
      acur.querySelector('.alllab').textContent =
        cnn ? '删除本页所有批注（' + cnn + '）' : '删除本页所有批注';
    }
    var aclearc = lb.querySelector('#aclearc'), aall = lb.querySelector('#aall');
    setOff(aclearc, n === 0);
    setOff(aall, n === 0);
    if (aall) { aall.querySelector('.alllab').textContent = n ? '删除全部批注（' + n + '）' : '删除全部批注'; }
    setOff(aexp, n === 0);
    if (aexp) {
      aexp.title = n ? (EXPORT_TIP + '（' + n + ' 条批注）') : '还没有批注，无需导出';
    }
    if (fab) {
      fab.classList.toggle('on', n > 0);
      fab.textContent = n > 0 ? (FAB_LABEL + '（' + n + ' 条批注）') : FAB_LABEL;
    }
    refreshAnnoNav();
  }

  /* ------------------------------------------------ 报告缩略图上的批注 */
  function paintThumbs() {
    queueDraft();
    updateExportBtns();
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
      var fig = img.closest ? img.closest('figure') : null;
      if (!fig) { return; }
      var c = fig.querySelector('.thanno');
      if (!c) { return; }
      var host = c.parentNode, ir = img.getBoundingClientRect(), hr = host.getBoundingClientRect();
      var W = ir.width, H = ir.height;
      if (!W || !H) { return; }
      var dpr = window.devicePixelRatio || 1;
      var needW = Math.round(W * dpr), needH = Math.round(H * dpr);
      // 尺寸没变就别重设 canvas：重设会清空并重新分配，几十张缩略图时很贵
      if (c.width !== needW || c.height !== needH) {
        c.width = needW; c.height = needH;
      }
      c.style.width = W + 'px'; c.style.height = H + 'px';
      c.style.left = (ir.left - hr.left) + 'px'; c.style.top = (ir.top - hr.top) + 'px';
      var g = c.getContext('2d');
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, H);
      var items = ANNOS[img.id] || [];
      items.forEach(function (it) { drawItem(g, it, W, H); });
      fig.classList.toggle('hasann', items.length > 0);
      var badge = fig.querySelector('.badge');
      if (badge) { badge.textContent = items.length ? String(items.length) : ''; }
    });
  }
  /* ------------------------------------------------ 主视图：带批注图片导航 */
  function annotatedImages() {
    var out = [];
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
      if ((ANNOS[img.id] || []).length) { out.push(img); }
    });
    return out;
  }
  var annList = [], annIdx = -1, annCurId = '';
  function annFigure(img) {
    return (img && img.closest ? img.closest('figure') : null) || img;
  }
  function annMark(fig) {
    Array.prototype.forEach.call(document.querySelectorAll('.shot.anncur'), function (f) {
      if (f !== fig) { f.classList.remove('anncur'); }
    });
    if (fig) { fig.classList.add('anncur'); }
  }
  function annFindId(arr, id) {
    for (var i = 0; i < arr.length; i++) { if (arr[i].id === id) { return i; } }
    return -1;
  }
  function annLabel() {
    if (!annnum) { return; }
    if (!annList.length) {
      anncur.textContent = '0'; anntot.textContent = '0';
      annnum.title = '还没有带批注的图片';
      return;
    }
    var cur = annIdx >= 0 ? annIdx + 1 : 1;
    anncur.textContent = String(cur);
    anntot.textContent = String(annList.length);
    annnum.title = '当前是第 ' + cur + ' / ' + annList.length + ' 张带批注图片，点击回到当前页';
  }
  function refreshAnnoNav() {
    annList = annotatedImages();
    if (!annav) { return; }
    if (!annList.length) {
      annav.classList.remove('on'); annIdx = -1; annCurId = '';
      annprev.disabled = annnext.disabled = true;
      annMark(null); annLabel(); return;
    }
    annav.classList.add('on');
    var keep = annFindId(annList, annCurId);
    if (keep >= 0) { annIdx = keep; }
    else if (annIdx < 0 || annIdx >= annList.length) {
      var c = annCentered(annList);
      annIdx = c >= 0 ? c : 0;
    }
    annCurId = annList[annIdx].id;
    annprev.disabled = annnext.disabled = annList.length < 2;
    annLabel();
    annMark(annFigure(annList[annIdx]));
  }
  // 取“视野里最靠上的那张带批注图片”作为当前位置：在页顶时就是第一张，
  // 滚到页底时第一张已经只剩一条边，会自动落到下一张。
  function annCentered(arr) {
    var vh = window.innerHeight || 800, line = vh * 0.15;
    for (var i = 0; i < arr.length; i++) {
      var r = arr[i].getBoundingClientRect();
      if (r.bottom > line && r.top < vh * 0.8) { return i; }
    }
    return -1;
  }
  // 平滑卷动：把目标图框放到屏幕中部；受文档首尾限制时滚到能到的位置。
  function annScrollTo(fig) {
    var r = fig.getBoundingClientRect();
    var maxY = Math.max(0, (document.documentElement.scrollHeight - window.innerHeight));
    var targetY = window.scrollY + r.top - (window.innerHeight - r.height) / 2;
    targetY = Math.max(0, Math.min(maxY, targetY));
    var startY = window.scrollY, t0 = 0, dur = 460;
    function frame(t) {
      if (!t0) { t0 = t; }
      var p = Math.min(1, (t - t0) / dur);
      var e = 1 - Math.pow(1 - p, 3);
      window.scrollTo(0, startY + (targetY - startY) * e);
      if (p < 1) { requestAnimationFrame(frame); }
    }
    requestAnimationFrame(frame);
  }
  function annSetCurrent(img, scroll) {
    var arr = annotatedImages();
    var i = arr.indexOf(img);
    if (i < 0) { return; }
    annList = arr; annIdx = i; annCurId = img.id;
    annLabel();
    annMark(annFigure(img));
    if (scroll) { annScrollTo(annFigure(img)); }
  }
  function annGo(d) {
    var arr = annotatedImages();
    if (!arr.length) { return; }
    annList = arr;
    var keep = annFindId(arr, annCurId);
    if (keep >= 0) { annIdx = keep; }
    else if (annIdx < 0 || annIdx >= arr.length) {
      var c = annCentered(arr);
      annIdx = c >= 0 ? c : 0;
    }
    var target = (annIdx + d + arr.length) % arr.length;
    annIdx = target; annCurId = arr[target].id;
    annLabel();
    annMark(annFigure(arr[target]));
    annScrollTo(annFigure(arr[target]));
  }
  function annGoCurrent() {
    if (!annList.length) { return; }
    if (annIdx < 0 || annIdx >= annList.length) {
      var c = annCentered(annList);
      annIdx = c >= 0 ? c : 0;
    }
    annCurId = annList[annIdx].id;
    annLabel();
    annMark(annFigure(annList[annIdx]));
    annScrollTo(annFigure(annList[annIdx]));
  }

  var thumbTimer = null;
  function scheduleThumbs() {
    if (thumbTimer) { clearTimeout(thumbTimer); }
    thumbTimer = setTimeout(function () { thumbTimer = null; paintThumbs(); }, 80);
  }

  /* ------------------------------------------------ 灯箱：尺寸与位移 */
  function captionNode(img) {
    var fig = img.closest ? img.closest('figure') : null;
    return fig ? fig.querySelector('figcaption') : null;
  }
  function allGroups() {
    if (groups.length) { return groups; }
    var map = {}, order = [];
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (el) {
      var key = el.getAttribute('data-gal') || '';
      if (!map[key]) { map[key] = []; order.push(key); }
      map[key].push(el);
    });
    groups = order.map(function (k) { return map[k]; });
    return groups;
  }
  function galleryOf(img) {
    var key = img.getAttribute('data-gal') || '';
    return Array.prototype.filter.call(document.querySelectorAll('img.zm'), function (el) {
      return (el.getAttribute('data-gal') || '') === key;
    });
  }
  function fitSize(img) {
    var nw = parseFloat(img.getAttribute('data-w')) || img.naturalWidth || 1000,
        nh = parseFloat(img.getAttribute('data-h')) || img.naturalHeight || 1414;
    var maxW = Math.max(window.innerWidth - 170, 240);
    var maxH = Math.max(window.innerHeight - 215, 240);   // 上方留给工具条
    var f = Math.min(maxW / nw, maxH / nh, 1);
    return { w: Math.round(nw * f), h: Math.round(nh * f) };
  }
  function clampPan() {
    var mx = Math.max(fitW * (scale - 1) / 2, 0), my = Math.max(fitH * (scale - 1) / 2, 0);
    tx = Math.min(mx, Math.max(-mx, tx));
    ty = Math.min(my, Math.max(-my, ty));
  }
  var CHROME_TIMER = 0;
  function scheduleChrome() {
    // 拖动/绘制过程中每帧都会 paint()，没必要每帧都扫全文档去更新按钮和“带批注图片”
    // 导航；合并成 120ms 一次，避免拖动时反复强制布局。
    if (CHROME_TIMER) { return; }
    CHROME_TIMER = setTimeout(function () { CHROME_TIMER = 0; updateExportBtns(); }, 120);
  }
  function paint() {
    queueDraft();
    big.style.width = (fitW * scale).toFixed(1) + 'px';
    big.style.height = (fitH * scale).toFixed(1) + 'px';
    big.style.transform = 'translate(' + tx.toFixed(1) + 'px,' + ty.toFixed(1) + 'px)';
    big.style.cursor = tool ? 'crosshair' : (scale > 1 ? (drag ? 'grabbing' : 'grab') : 'default');
    if (txt && txt.style.display === 'block') { layoutText(); }
    paintAnno();
    scheduleChrome();
  }
  function syncGnav() {
    var on = groups.length > 1;
    if (gnav) { gnav.classList.toggle('on', on); }
    if (on && gnum) { gnum.textContent = (gidx + 1) + ' / ' + groups.length; }
  }
  function show(keepView) {
    commitText();
    if (!list.length) { return; }
    // 换图/换页时清掉未完成的拖拽状态：否则“按住鼠标按 ←”或“拖到一半 Esc”，
    // 松手时会把批注提交到切换后的页面上。
    draft = null; mode = null; d0 = null; drag = null; moved = false;
    lastDrop = null; blankDbl = null;
    if (txt.style.display === 'block') { txt.style.display = 'none'; pending = ''; }
    var img = list[idx];
    cur = img;
    big.src = img.getAttribute('data-big') || img.src;
    var s = fitSize(img);
    fitW = s.w; fitH = s.h;
    if (keepView) {
      tx = -(u - 0.5) * fitW * scale;
      ty = -(v - 0.5) * fitH * scale;
    } else {
      scale = 1; tx = 0; ty = 0; u = 0.5; v = 0.5;
    }
    sel = null;
    clampPan(); paint();

    cap.textContent = '';
    var fc = captionNode(img);
    if (fc) {
      Array.prototype.forEach.call(fc.childNodes, function (n) { cap.appendChild(n.cloneNode(true)); });
    }
    if (list.length > 1) {
      var b = document.createElement('b');
      b.textContent = '　' + (idx + 1) + ' / ' + list.length;
      cap.appendChild(b);
    }
    syncGnav();
    prev.hidden = next.hidden = list.length < 2;
  }
  function rememberView() {
    var w = fitW * scale || 1, h = fitH * scale || 1;
    u = Math.min(1.2, Math.max(-0.2, 0.5 - tx / w));
    v = Math.min(1.2, Math.max(-0.2, 0.5 - ty / h));
  }
  function step(d) {
    if (list.length < 2) { return; }
    rememberView();
    commitText();
    idx = (idx + d + list.length) % list.length;
    show(true);
  }
  function zoomAt(factor, cx, cy) {
    var rect = stage.getBoundingClientRect();
    var x = cx - rect.left - rect.width / 2, y = cy - rect.top - rect.height / 2;
    var ns = Math.min(MAX, Math.max(MIN, scale * factor));
    if (Math.abs(ns - scale) < 0.0005) { return; }
    var k = ns / scale, qx = x - tx, qy = y - ty;
    scale = ns;
    tx = x - qx * k; ty = y - qy * k;
    if (scale <= MIN + 0.0001) { scale = MIN; tx = 0; ty = 0; }
    clampPan(); paint();
    if (txt.style.display === 'block') { syncPending(); }
  }
  function jumpGroup(d) {
    var gs = allGroups();
    if (gs.length < 2) { return; }
    commitText();
    gidx = (gidx + d + gs.length) % gs.length;
    list = gs[gidx];
    // 优先落在差异标注图上（io- 前缀）；单侧页没有差异图时退回第一张
    idx = 0;
    for (var i = 0; i < list.length; i++) {
      if ((list[i].id || '').indexOf('io-') === 0) { idx = i; break; }
    }
    show(false);
  }
  var lastFocus = null;
  function open(img) {
    allGroups();
    opened = img;
    var key = img.getAttribute('data-gal') || '';
    list = galleryOf(img);
    gidx = 0;
    groups.forEach(function (g, i) { if (g[0] && (g[0].getAttribute('data-gal') || '') === key) { gidx = i; } });
    idx = Math.max(list.indexOf(img), 0);
    hideFlies();
    setTool(null);
    lastFocus = document.activeElement;
    lb.classList.add('on');
    document.body.style.overflow = 'hidden';
    show(false);
    try { lb.focus({ preventScroll: true }); } catch (err) { lb.focus(); }
  }
  function closeNow() {
    var target = list.length ? list[idx] : null;
    var block = target && target.closest ? target.closest('.pg') : null;
    commitText();
    hideFlies();
    sel = null;
    draft = null; mode = null; d0 = null; drag = null; moved = false;
    lastDrop = null; blankDbl = null;
    cf.classList.remove('on');
    PENDING_ALL = false; PENDING_CUR = false;
    wheel.classList.remove('on');
    if (txt.style.display === 'block') { txt.style.display = 'none'; pending = ''; }
    lb.classList.remove('on');
    big.removeAttribute('src');
    big.style.transform = '';
    big.style.width = big.style.height = '';
    document.body.style.overflow = '';
    scale = 1; tx = 0; ty = 0;
    paintAnno();
    if (lastFocus && lastFocus.focus) {
      try { lastFocus.focus({ preventScroll: true }); } catch (err) {}
    }
    lastFocus = null;
    if (block && target !== opened) {
      block.scrollIntoView({ block: 'start', inline: 'nearest' });
    }
    opened = null;
  }
  function requestClose() {
    queueDraft();
    closeNow();
  }

  /* ------------------------------------------------ 保存 */
  function saveName() {
    return baseName().replace(/\.html?$/i, '') + '-annotated.html';
  }
  function baseName() {
    var p = (location.pathname || '').split('/').pop() || '';
    try { p = decodeURIComponent(p); } catch (e) { /* 非法转义就保持原样 */ }
    return p && /\.html?$/i.test(p) ? p : 'diffpdf_report.html';
  }
  function htmlWithAnnos() {
    var root = document.documentElement.cloneNode(true);
    var store = root.querySelector('#anno-store');
    // 记下导出时间：重开这份文件时，只有更晚的本机草稿才允许覆盖内嵌批注
    store.textContent = JSON.stringify({ v: 1, t: Date.now(), items: ANNOS }).replace(/<\//g, '<\\/');
    var l = root.querySelector('#lb');
    l.classList.remove('on');
    Array.prototype.forEach.call(l.querySelectorAll('.fly,.wheel,.cf'), function (el) { el.classList.remove('on'); });
    Array.prototype.forEach.call(root.querySelectorAll('.toast'), function (el) { el.classList.remove('on'); });
    // 正在输入的文字框只存在于运行时：不清掉的话，导出件重新打开时
    // paintAnno() 会按旧的 data-nx/ny 在图上画出幽灵占位文字。
    Array.prototype.forEach.call(root.querySelectorAll('.txtin'), function (el) {
      ['style', 'value', 'data-nx', 'data-ny'].forEach(function (a) { el.removeAttribute(a); });
    });
    var bim = l.querySelector('.stage img');
    bim.removeAttribute('src');
    bim.removeAttribute('style');
    bim.className = '';
    var ac = l.querySelector('canvas.anno');
    ['width', 'height'].forEach(function (a) { ac.removeAttribute(a); });
    var cp = l.querySelector('.cap');
    if (cp) { cp.textContent = ''; }
    Array.prototype.forEach.call(root.querySelectorAll('.thanno'), function (c) {
      ['width', 'height', 'style'].forEach(function (a) { c.removeAttribute(a); });
    });
    Array.prototype.forEach.call(root.querySelectorAll('.shot'), function (f) {
      f.classList.remove('anncur');
      var im = f.querySelector('img.zm'), b = f.querySelector('.badge');
      var cn = (im && ANNOS[im.id] ? ANNOS[im.id].length : 0);
      f.classList.toggle('hasann', cn > 0);
      if (b) { b.textContent = cn > 0 ? String(cn) : ''; }
    });
    root.querySelector('body').removeAttribute('style');
    return '<!DOCTYPE html>\n' + root.outerHTML;
  }
  function saveTo(name) {
    // 页面自带保存动作时交给它（commentpdf 走接口写回 PDF）；返回值决定关闭前是否还提示未保存
    if (window.LB_SAVE) {
      return Promise.resolve(window.LB_SAVE(ANNOS, name)).then(function (ok) {
        if (ok) { SAVED_JSON = JSON.stringify(ANNOS); }
        return !!ok;
      });
    }
    // 一律另存：只写新文件，不依赖 File System Access（showSaveFilePicker）
    var html = htmlWithAnnos();
    var blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
    SAVED_JSON = JSON.stringify(ANNOS);
    flash('已另存 ' + name);
    return Promise.resolve(true);
  }
  function flash(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add('on');
    clearTimeout(flash.t);
    flash.t = setTimeout(function () { toastEl.classList.remove('on'); }, 1800);
  }

  /* ------------------------------------------------ 文字输入 */
  function layoutText() {
    if (txt.style.display !== 'block') { return; }
    var b = imgBox();
    var fpx = Math.max(5, fs * b.w / REF);   // 与 Canvas 的 textPad 同一公式，不再用 60px 封顶
    var content = pending || (editing ? '' : (txt.getAttribute('placeholder') || ''));
    var bw = 1, padL = 7, padR = 2, padT = 1.5, padB = 2.5, lh = fpx * 1.06;
    var fb = fontBox(fpx);
    var halfLead = (lh - (fb.asc + fb.desc)) / 2;
    var tw = Math.max(40, Math.ceil(measure(content, fpx)) + padL + padR + bw * 2 + 5);
    // 输入框宽度与左边起点按 Canvas 的真实墨迹算：字符步进宽度通常小于墨迹，
    // 只按 measure() 算会让文字从框右侧探出去。
    var ink = inkOf({ t: 'text', text: content, fs: fs }, b.w);
    tw = Math.max(tw, Math.ceil(ink.w) + padL + padR + bw * 2 + 5);
    var th = Math.max(12, Math.ceil(lh) + padT + padB + bw * 2);
    var nx = parseFloat(txt.dataset.nx), ny = parseFloat(txt.dataset.ny);
    var p = toS(nx, ny);
    txt.style.fontSize = fpx.toFixed(1) + 'px';
    txt.style.lineHeight = lh.toFixed(1) + 'px';
    txt.style.padding = padT + 'px ' + padR + 'px ' + padB + 'px ' + padL + 'px';
    txt.style.borderWidth = bw + 'px';
    txt.style.width = tw + 'px';
    txt.style.height = th + 'px';
    // 输入框严格贴着落笔点，不做屏幕内夹紧：靠近右边缘时框和提示文字允许一起超出屏幕，
    // 保证输入位置与鼠标点击的位置一致。
    var left = p.x + ink.left - bw - padL;
    var top = p.y - bw - padT - halfLead - fpx * 0.12;

    txt.style.left = left + 'px';
    txt.style.top = top + 'px';
  }
  function editStyleRestore() {
    if (!editSaved) { return; }
    fs = editSaved.fs; tc = editSaved.tc; bc = editSaved.bc; ba = editSaved.ba; lw = editSaved.lw;
    editSaved = null;
  }
  function openText(n, edit) {
    editing = edit || null;
    editSaved = null;
    if (editing) {
      editSaved = { fs: fs, tc: tc, bc: bc, ba: ba, lw: lw };
      if (editing.fs) { fs = editing.fs; }
      if (editing.color) { tc = editing.color; }
      bc = editing.bg || '';
      ba = (typeof editing.bgA === 'number') ? editing.bgA : 1;
      if (editing.lw) { lw = editing.lw; }
    }
    txt.value = editing ? (editing.text || '') : '';
    pending = txt.value;
    txt.dataset.nx = editing ? editing.x0 : n.x;
    txt.dataset.ny = editing ? editing.y0 : n.y;
    txt.style.display = 'block';
    layoutText();
    syncPending();
    txt.focus();
    if (editing) {   // 双击编辑时全选，打字直接替换，不用先删
      try { txt.select(); } catch (err) {}
    }
  }
  function syncPending() {
    if (txt.style.display !== 'block') { return; }
    txt.style.color = 'transparent';          // 真正显示的文字在 Canvas 上
    txt.style.caretColor = tc;
    txt.style.background = 'transparent';
    txt.style.borderColor = editing ? tc : lc;
    layoutText();
    paintAnno();
  }
  function fontBox(px) {
    var m = measure.ctx || (measure.ctx = document.createElement('canvas').getContext('2d'));
    m.font = '600 ' + px.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    var t = m.measureText('国');
    return { asc: t.fontBoundingBoxAscent || px * 0.82, desc: t.fontBoundingBoxDescent || px * 0.22 };
  }
  function measure(str, px) {
    var m = measure.ctx || (measure.ctx = document.createElement('canvas').getContext('2d'));
    m.font = '600 ' + px.toFixed(1) + 'px -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif';
    return m.measureText(str).width;
  }
  function commitText() {
    if (txt.style.display !== 'block') { return; }
    var edit = editing, val = txt.value.trim();
    var nx = parseFloat(txt.dataset.nx), ny = parseFloat(txt.dataset.ny);
    pending = '';
    editing = null;
    txt.style.display = 'none';
    editStyleRestore();
    if (edit && cur) {
      if (val) {
        edit.text = val;
        sel = edit;
      } else {                              // 清空文字＝删掉这条批注
        var arr = ANNOS[cur.id] || [], at = arr.indexOf(edit);
        if (at >= 0) { arr.splice(at, 1); }
        if (!arr.length) { delete ANNOS[cur.id]; }
        sel = null;
      }
      paint(); paintThumbs();
      return;
    }
    if (val && cur && nx === nx && ny === ny) {
      var it = { t: 'text', x0: nx, y0: ny, x1: nx, y1: ny, text: val,
                 fs: fs, color: tc, bg: bc, bgA: ba, lw: lw };
      pushAnno(it);
      sel = it;
      paint(); paintThumbs();
    }
  }
  function rgba(hex, a) {
    var h = (hex || '#12141a').replace('#', '');
    if (h.length === 3) { h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]; }
    return 'rgba(' + parseInt(h.substr(0, 2), 16) + ',' + parseInt(h.substr(2, 2), 16) + ','
         + parseInt(h.substr(4, 2), 16) + ',' + a + ')';
  }
  function cancelText() {
    txt.style.display = 'none';
    pending = '';
    editing = null;
    editStyleRestore();
    txt.blur();
    paintAnno();
  }
  txt.addEventListener('mousedown', function (e) { e.stopPropagation(); });
  txt.addEventListener('input', function () { pending = txt.value; layoutText(); paintAnno(); });
  txt.addEventListener('compositionupdate', function (e) { pending = e.data || txt.value; layoutText(); paintAnno(); });
  txt.addEventListener('compositionend', function () { pending = txt.value; layoutText(); paintAnno(); });
  txt.addEventListener('keydown', function (e) {
    e.stopPropagation();
    if (e.isComposing || e.keyCode === 229) { return; }
    if (e.key === 'Escape') { e.preventDefault(); cancelText(); setTool(null); hideFlies(); }
    else if (e.key === 'Enter') { e.preventDefault(); commitText(); }
  });
  txt.addEventListener('blur', function () { commitText(); });
  txt.addEventListener('dblclick', function (e) {
    e.stopPropagation();
    // 双击同一位置＝放弃这条文字：输入框取消，二级工具条也一起收起（这是明确手势，不是误触）
    if (!txt.value.trim()) { cancelText(); setTool(null); hideFlies(); paint(); }
  });

  /* ------------------------------------------------ 工具与工具条 */
  function setShape(name) {
    shape = name;
    shapeIc.innerHTML = SHAPES[name];
    markShapeBtn(tool);
  }
  function setTool(t) {
    tool = t;
    cvs.classList.toggle('draw', !!tool);
    if (t && SHAPES[t]) { setShape(t); }      // 方框 / 圆 / 箭头 / 铅笔都要换图标
    markShapeBtn(t);
    gbShapes.classList.toggle('act', t === 'rect' || t === 'ellipse' || t === 'arrow' || t === 'path');
    gbText.classList.toggle('act', t === 'text');
    if (t !== 'text') { cancelText(); }
    paint();
  }
  function hideFlies() {
    sfly.classList.remove('on'); tfly.classList.remove('on');
    if (efly) { efly.classList.remove('on'); }
    wheel.classList.remove('on');
    gbShapes.classList.remove('open');
    gbText.classList.remove('open');
  }
  function showFly(which) {
    var on = which.classList.contains('on');
    hideFlies();
    if (!on) { which.classList.add('on'); }
  }
  // 强制打开某条二级工具条（快捷键用：再按同一个键不会把它关掉）
  function openFly(which) {
    hideFlies();
    which.classList.add('on');
  }

  function markShapeBtn(t) {
    Array.prototype.forEach.call(sfly.querySelectorAll('.sh'), function (b) {
      b.classList.toggle('act', b.getAttribute('data-shape') === (t || ''));
    });
  }
  // 选中一条已有批注时：把它的样式回填到二级工具条，并把对应的那一条弹出来
  function pickToolbar(it) {
    if (!it) { return; }
    if (it.t === 'text') {
      if (it.fs) { fs = it.fs; }
      if (it.color) { tc = it.color; }
      if (it.bg) { bc = it.bg; }
      if (typeof it.bgA === 'number') { ba = it.bgA; }
      fsIn.value = fs;
      baIn.value = ba;
      baOut.textContent = Math.round(ba * 100) + '%';
      hideFlies();
      tfly.classList.add('on');
    } else {
      if (it.lw) { lw = it.lw; }
      if (it.color) { lc = it.color; }
      lwIn.value = lw;
      markShapeBtn(it.t);
      hideFlies();
      sfly.classList.add('on');
    }
    syncSwatches();
    syncPending();
  }
  gbShapes.addEventListener('click', function (e) {
    e.stopPropagation(); showFly(sfly);
  });
  gbText.addEventListener('click', function (e) {
    e.stopPropagation();
    showFly(tfly);
    setTool('text');
  });
  Array.prototype.forEach.call(sfly.querySelectorAll('.sh'), function (b) {
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      setTool(b.getAttribute('data-shape'));
    });
  });
  aexp.addEventListener('click', function (e) {
    e.stopPropagation();
    if (!countAnnos()) { flash('还没有批注'); return; }
    saveTo(saveName());
  });
  fab.addEventListener('click', function () {
    if (!countAnnos()) { return; }
    saveTo(saveName());
  });
  lb.querySelector('#aclearc').addEventListener('click', function (e) {
    e.stopPropagation(); showFly(efly);
  });
  lb.querySelector('#aall').addEventListener('click', function (e) {
    e.stopPropagation(); askDelete(true);
  });
  lb.querySelector('#acur').addEventListener('click', function (e) {
    e.stopPropagation(); askDelete(false);
  });
  lb.querySelector('#aclear').addEventListener('click', function (e) {
    e.stopPropagation();
    if (!sel) { flash('先选中一条批注'); return; }
    var kind = sel.t === 'text' ? '文字框' : '线条';
    delSel();
    flash('已删除选中的' + kind);
  });

  var lwIn = lb.querySelector('#alw');
  lwIn.addEventListener('input', function () {
    var v = parseFloat(lwIn.value);
    if (v === v) { lw = Math.min(60, Math.max(1, Math.round(v))); syncPending();
      if (sel && sel.lw) { sel.lw = lw; paint(); } }
  });
  var fsIn = lb.querySelector('#afs');
  fsIn.addEventListener('input', function () {
    var v = parseFloat(fsIn.value);
    if (v === v) { fs = Math.min(160, Math.max(8, Math.round(v))); syncPending();
      if (sel && sel.t === 'text') { sel.fs = fs; paint(); } }
  });
  var baIn = lb.querySelector('#aba'), baOut = lb.querySelector('#abav');
  baIn.addEventListener('input', function () {
    ba = parseFloat(baIn.value);
    baOut.textContent = Math.round(ba * 100) + '%';
    syncPending();
    if (sel && sel.t === 'text') { sel.bgA = ba; paint(); }
  });

  Array.prototype.forEach.call(lb.querySelectorAll('.cw'), function (b) {
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      openWheel(b.getAttribute('data-role'), b);
    });
  });
  wcvs.addEventListener('click', function (e) {
    var r = wcvs.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    var dx = x - 75, dy = y - 75, dist = Math.sqrt(dx * dx + dy * dy);
    if (dist > 74) { return; }
    wheelHue = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
    wheelSat = Math.min(1, dist / 74);
    applyWheelColor();
  });
  lb.querySelector('#wv').addEventListener('input', function () {
    // 只改选中的颜色（图例），不重绘整个色轮
    wheelVal = parseFloat(this.value); applyWheelColor();
  });
  wheel.querySelector('.wok').addEventListener('click', function (e) {
    e.stopPropagation(); wheel.classList.remove('on');
  });

  /* ------------------------------------------------ 画布上的落笔 */
  function beginCanvas(e) {
    if (!cur || !tool) { return; }
    e.preventDefault(); e.stopPropagation();
    var n = toN(e.clientX, e.clientY);
    if (n.x < 0 || n.x > 1 || n.y < 0 || n.y > 1) { commitText(); return; }
    // 同一位置再次按下（双击）→ 退出当前绘制/文字工具
    var now = Date.now();
    if (lastDrop && now - lastDrop.t < 420 &&
        Math.abs(e.clientX - lastDrop.x) < 7 && Math.abs(e.clientY - lastDrop.y) < 7) {
      lastDrop = null;
      draft = null;
      dblGuard = now;          // 双击退出工具后，画布失去 pointer-events，这次 click 会落到遮罩层
      commitText();
      setTool(null);
      hideFlies();
      paint();
      e.preventDefault(); e.stopPropagation();
      return;
    }
    lastDrop = { t: now, x: e.clientX, y: e.clientY };
    // 已有选中框时，先响应手柄缩放/内部拖动，避免误生成下一条批注
    if (sel) {
      var bb0 = imgBox();
      var hd = sel.t === 'text' ? null : handleAt(n, bb0);
      if (hd) {
        var bbx = bbPx(ctx, sel, bb0.w, bb0.h);
        d0 = { handle: hd, n: n, snap: JSON.parse(JSON.stringify(sel)), bb: bbx };
        mode = 'resize';
        e.preventDefault(); e.stopPropagation();
        return;
      }
      if (topHit(n) === sel) {
        d0 = { n: n, snap: JSON.parse(JSON.stringify(sel)), moved: 0 };
        mode = 'move';
        e.preventDefault(); e.stopPropagation();
        return;
      }
    }
    if (tool === 'text') {
      commitText();                 // 已有文字先落盘，不丢失
      openText(n);
      return;
    }
    draft = { t: tool, x0: n.x, y0: n.y, x1: n.x, y1: n.y, pts: [[n.x, n.y]],
              color: lc, lw: lw, fs: fs, text: '', bg: bc, bgA: ba };
    mode = 'draw';
    moved = false;
    paintAnno();
  }
  cvs.addEventListener('mousedown', function (e) {
    if (POINTER_BUSY) { return; }
    beginCanvas(e);
  });
  // 触屏/手写笔走 pointer 事件：鼠标继续用 mousedown，避免同一手势触发两次
  cvs.addEventListener('pointerdown', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = true;
    try { cvs.setPointerCapture(e.pointerId); } catch (err) {}
    beginCanvas(e);
  });
  function cursorForHandle(h) {
    if (h === 'nw' || h === 'se') { return 'nwse-resize'; }
    if (h === 'ne' || h === 'sw') { return 'nesw-resize'; }
    return 'crosshair';
  }
  cvs.addEventListener('mousemove', function (e) {
    if (!cur || !tool) { return; }
    if (!sel) { cvs.style.cursor = 'crosshair'; return; }
    var n = toN(e.clientX, e.clientY), h = handleAt(n, imgBox());
    if (h) { cvs.style.cursor = cursorForHandle(h); return; }
    cvs.style.cursor = (topHit(n) === sel) ? 'move' : 'crosshair';
  });
  function moveGesture(e) {
    // 松手发生在窗口外时浏览器不会再发 mouseup：移动事件里发现按键已松开，
    // 就按“结束手势”处理，避免下一次点击莫名其妙补一条批注。
    // 触屏/手写笔不走这条判断（buttons 的语义在各浏览器上不一致），由 pointerup 收尾。
    if (!POINTER_BUSY && mode && e.buttons === 0) { endGesture(e); return; }
    if (mode === 'draw' && draft) {
      var b = imgBox();
      var n = clamp01(toN(e.clientX, e.clientY));
      if (e.shiftKey && (draft.t === 'rect' || draft.t === 'ellipse')) {
        n = snapSquare(draft, n, b);
      }
      draft.x1 = n.x; draft.y1 = n.y;
      if (draft.t === 'path') {
        if (e.shiftKey) {
          if (!draft.leg) {                 // 第一次按下 Shift：以当前落笔点为锚
            var last = draft.pts[draft.pts.length - 1] || [draft.x0, draft.y0];
            draft.leg = { ax: last[0], ay: last[1], keep: draft.pts.slice(0, -1) };
          }
          var e2 = snapRay(draft.leg.ax, draft.leg.ay, n, b);
          draft.pts = draft.leg.keep.concat([[draft.leg.ax, draft.leg.ay], [e2.x, e2.y]]);
          draft.x1 = e2.x; draft.y1 = e2.y;
        } else {
          draft.leg = null;                 // 松开 Shift：接着自由画
          draft.pts.push([n.x, n.y]);
        }
      }
      paintAnno();
      return;
    }
    if (mode === 'pan' && d0) {
      var dx = e.clientX - d0.x, dy = e.clientY - d0.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) { moved = true; }
      tx = d0.tx + dx; ty = d0.ty + dy;
      clampPan(); paint();
      return;
    }
    if ((mode === 'move' || mode === 'resize') && sel && d0) {
      var bb = imgBox();
      var nn = toN(e.clientX, e.clientY);
      var step = (Math.abs(nn.x - d0.n.x) + Math.abs(nn.y - d0.n.y)) * (bb.w + bb.h) / 2;
      if (mode === 'move') {
        shiftItem(sel, nn.x - d0.n.x, nn.y - d0.n.y);
        d0.n = nn; boundItem(sel);
      } else {
        applyHandle(sel, d0.handle, clamp01(nn), d0.snap, d0.bb);
      }
      d0.moved = (d0.moved || 0) + step;
      paint(); return;
    }
  }
  window.addEventListener('mousemove', function (e) {
    if (POINTER_BUSY) { return; }
    moveGesture(e);
  });
  window.addEventListener('pointermove', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    moveGesture(e);
  });
  window.addEventListener('mouseup', function (e) {
    if (POINTER_BUSY) { return; }
    endGesture(e);
  });
  window.addEventListener('pointerup', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = false;
    endGesture(e);
  });
  window.addEventListener('pointercancel', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = false;
    cancelGesture();          // 被系统取消的笔画要丢弃，不能当成“画完了”提交
  });
  function cancelGesture() {
    if (mode === 'draw') { draft = null; paintAnno(); }
    else if (mode === 'move' || mode === 'resize') { paintThumbs(); }
    mode = null; d0 = null; drag = null; moved = false;
  }
  function endGesture(e) {
    if (mode === 'draw' && draft) {
      var it = draft; draft = null; mode = null;
      var b = imgBox();
      var n = clamp01(toN(e.clientX, e.clientY));
      if (e.shiftKey && (it.t === 'rect' || it.t === 'ellipse')) {
        n = snapSquare(it, n, b);
        it.x1 = n.x; it.y1 = n.y;
      } else if (e.shiftKey && it.t === 'path' && it.leg) {
        var e2 = snapRay(it.leg.ax, it.leg.ay, n, b);
        it.pts = it.leg.keep.concat([[it.leg.ax, it.leg.ay], [e2.x, e2.y]]);
        it.x1 = e2.x; it.y1 = e2.y;
      }
      delete it.leg;
      var a = { x: it.x0 * b.w, y: it.y0 * b.h }, c = { x: it.x1 * b.w, y: it.y1 * b.h };
      var dist = Math.sqrt((c.x - a.x) * (c.x - a.x) + (c.y - a.y) * (c.y - a.y));
      if (it.t === 'path') {
        // 闭合笔画的起点和终点可能很近，但轨迹本身很大；按包围盒尺寸判断。
        var pts = it.pts || [];
        var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        pts.forEach(function (p) {
          minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
          minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
        });
        var bw = (maxX - minX) * b.w, bh = (maxY - minY) * b.h;
        if (pts.length < 2 || Math.max(bw, bh) < 3) { paintAnno(); return; }
      } else if (dist < 4) { paintAnno(); return; }
      pushAnno(it);
      sel = it;
      paint(); paintThumbs();
      pickToolbar(it);
      return;
    }
    if (mode === 'move' || mode === 'resize') {
      paintThumbs();
    }
    if (mode === 'pan') { mode = null; d0 = null; if (drag) { drag = null; } paint(); return; }
    mode = null; d0 = null; drag = null;
  }

  // 焦点离开窗口（点浏览器外、切到别的应用）时收不到 mouseup，这里兜底结束手势
  window.addEventListener('blur', function () {
    if (!mode) { return; }
    cancelGesture();
    paintAnno();
  });

  /* ------------------------------------------------ 灯箱里的鼠标 */
  Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
    img.addEventListener('click', function (e) {
      e.stopPropagation();
      if ((ANNOS[img.id] || []).length) { annSetCurrent(img, false); }   // 点哪张，当前页就换成哪张
      open(img);
    });
    img.title = HINT;
    img.addEventListener('load', scheduleThumbs);
  });

  prev.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); step(-1); });
  next.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); step(1); });
  gprev.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); jumpGroup(-1); });
  gnext.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); jumpGroup(1); });
  annprev.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); annGo(-1); });
  annnext.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); annGo(1); });
  annnum.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); annGoCurrent(); });
  xbtn.addEventListener('click', function (e) { e.stopPropagation(); requestClose(); });
  stage.addEventListener('click', function (e) {
    if (e.target === stage && !moved) {
      // 点图片外的空白只收工具/取消选中，不关闭灯箱；关闭仍用 X 或 Esc
      if (tool) { commitText(); setTool(null); hideFlies(); }
      else if (sel) { sel = null; paint(); }
    }
    moved = false;
  });
  // 编辑文字时双击图片外的空白，也结束编辑（提交当前内容）
  stage.addEventListener('dblclick', function (e) {
    if (e.target !== stage || !editing) { return; }
    e.preventDefault(); e.stopPropagation();
    commitText();
    setTool(null); hideFlies(); sel = null; paint();
  });

  big.addEventListener('mousemove', function (e) {
    if (!cur || tool || mode === 'pan' || mode === 'resize') { return; }
    var n = toN(e.clientX, e.clientY);
    if (sel) {
      var h = handleAt(n, imgBox());
      if (h) { big.style.cursor = cursorForHandle(h); return; }
    }
    var hit = topHit(n);
    big.style.cursor = hit ? (hit === sel ? 'move' : 'default') : (scale > 1 ? 'grab' : 'default');
  });
  var blankDbl = null;   // 空白处双击计时：两次落在同一处才收工具条，单击不动
  function beginBig(e) {
    if (!cur) { return; }
    // 每次按下都重置“刚才拖动过”的标志，否则上一轮平移留下的 true
    // 会吞掉这一次点空白的 click（现在点空白不再关闭灯箱）。
    moved = false;
    var n = toN(e.clientX, e.clientY);
    if (sel) {
      var h = handleAt(n, imgBox());
      if (h) {
        var bb = imgBox();
        var bbx = bbPx(ctx, sel, bb.w, bb.h);
        d0 = { handle: h, n: n, snap: JSON.parse(JSON.stringify(sel)), bb: bbx };
        mode = 'resize';
        e.preventDefault(); e.stopPropagation();
        return;
      }
    }
    var hit = topHit(n);
    if (hit) {
      sel = hit;
      d0 = { n: n, snap: JSON.parse(JSON.stringify(hit)) };

      blankDbl = null;
      mode = 'move';
      d0.moved = 0;
      e.preventDefault(); e.stopPropagation();
      paint();
      pickToolbar(hit);
      return;
    }
    // 空白处：没有工具在手时，同一位置连点两下＝收起二级工具条（单击仍然不收起）
    var nowB = Date.now();
    var isBlankDbl = blankDbl && nowB - blankDbl.t < 420 &&
        Math.abs(e.clientX - blankDbl.x) < 7 && Math.abs(e.clientY - blankDbl.y) < 7;
    blankDbl = isBlankDbl ? null : { t: nowB, x: e.clientX, y: e.clientY };
    if (isBlankDbl && !tool) { hideFlies(); }
    sel = null;
    if (scale > MIN) {
      drag = { x: e.clientX, y: e.clientY, tx: tx, ty: ty };
      d0 = drag; mode = 'pan'; moved = false;
      e.preventDefault();
      paint();
    } else {
      paint();
    }
  }
  big.addEventListener('mousedown', function (e) {
    if (POINTER_BUSY) { return; }
    beginBig(e);
  });
  big.addEventListener('pointerdown', function (e) {
    if (!e.pointerType || e.pointerType === 'mouse') { return; }
    POINTER_BUSY = true;
    try { big.setPointerCapture(e.pointerId); } catch (err) {}
    beginBig(e);
  });
  // 双击已落盘的文字：在原位置打开输入框改字；
  // 编辑文字时双击图片空白：提交并结束编辑，不新增文字、不关灯箱。
  big.addEventListener('dblclick', function (e) {
    if (!lb.classList.contains('on') || !cur || tool) { return; }
    var n = toN(e.clientX, e.clientY), hit = topHit(n);
    if (editing && (!hit || hit.t !== 'text')) {
      e.preventDefault(); e.stopPropagation();
      commitText();
      setTool(null); hideFlies(); sel = null; paint();
      return;
    }
    if (!hit || hit.t !== 'text') { return; }
    e.preventDefault(); e.stopPropagation();
    commitText();
    sel = null;
    hideFlies();
    openText(n, hit);
  });
  lb.addEventListener('wheel', function (e) {
    e.preventDefault();
    if (!lb.classList.contains('on')) { return; }
    // deltaMode 不统一：像素(0)/行(1)/页(2)，不归一化的话 Firefox 滚一格几乎不动
    var dy = e.deltaY || 0;
    if (e.deltaMode === 1) { dy *= 16; } else if (e.deltaMode === 2) { dy *= 400; }
    zoomAt(Math.exp(-dy * 0.0015), e.clientX, e.clientY);
  }, { passive: false });

  window.addEventListener('resize', function () {
    if (lb.classList.contains('on') && cur) {
      var s = fitSize(cur);           // 窗口变了要重算适配尺寸，否则图会溢出/过小
      fitW = s.w; fitH = s.h;
      clampPan(); paint();
    }
    scheduleThumbs();
  });

  /* ------------------------------------------------ 键盘 */
  document.addEventListener('keydown', function (e) {
    if (!lb.classList.contains('on')) { return; }
    var t = e.target, k = e.key;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT')) { return; }
    // 焦点在按钮上时，Enter/Space 归按钮自己：否则按 Enter 会被全局快捷键
    // 改成“进入文字工具”，按钮本身反而毫无反应。Delete 不受影响，仍然删批注。
    if (t && t.tagName === 'BUTTON' && (k === 'Enter' || k === ' ')) { return; }
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      if (k === 'c' || k === 'C' || e.keyCode === 67) {
        if (copySel()) { e.preventDefault(); }
        return;
      }
      if (k === 'v' || k === 'V' || e.keyCode === 86) {
        if (pasteSel()) { e.preventDefault(); }
        return;
      }
    }
    if (k === 'Delete' || k === 'Backspace') {
      if (delSel()) { e.preventDefault(); }
      return;
    }
    if (k === 'x' || k === 'X' || e.keyCode === 88) { e.preventDefault(); requestClose(); return; }
    if (k === 'Enter' && !tool) { e.preventDefault(); setTool('text'); openFly(tfly); return; }
    if (k === 'ArrowRight' || e.keyCode === 39) { e.preventDefault(); step(1); return; }
    if (k === 'ArrowLeft' || e.keyCode === 37) { e.preventDefault(); step(-1); return; }
    if (k === 'ArrowDown' || e.keyCode === 40) { e.preventDefault(); jumpGroup(1); return; }
    if (k === 'ArrowUp' || e.keyCode === 38) { e.preventDefault(); jumpGroup(-1); return; }
    if (k === 'Escape' || e.keyCode === 27) {
      e.preventDefault();
      if (txt.style.display === 'block') { cancelText(); setTool(null); hideFlies(); return; }
      if (tool) { setTool(null); hideFlies(); return; }
      if (sel) { sel = null; paint(); return; }
      requestClose();
      return;
    }
    if (!e.ctrlKey && !e.metaKey && !e.altKey) {
      // 快捷键都落在左手能摸到的位置：R 方框 / E 圆 / A 箭头 / T 文字 / D 铅笔
      var m = { r: 'rect', e: 'ellipse', a: 'arrow', t: 'text', d: 'path' }[k.toLowerCase()];
      if (m) { e.preventDefault(); setTool(m); openFly(m === 'text' ? tfly : sfly); }
    }
  });

  cf.addEventListener('click', function (e) {
    var act = e.target.getAttribute('data-act');
    if (!act) { return; }
    e.stopPropagation();
    cf.classList.remove('on');
    if (act === 'clear') {
      if (PENDING_ALL) { clearAll(); } else if (PENDING_CUR) { clearPage(); }
      PENDING_ALL = false; PENDING_CUR = false;
    } else if (act === 'cancel') { PENDING_ALL = false; PENDING_CUR = false; }
  });
  // 点背景不再自动收起二级工具条：放下文字输入框时 click 的 target 会落到 #lb 上，
  // 会被误判成“点了空白”。收起只保留三种：按 Esc、再点同一个工具按钮、关灯箱。
  window.addEventListener('mousedown', function (e) {
    if (!wheel.classList.contains('on')) { return; }
    if (wheel.contains(e.target) || (e.target.closest && e.target.closest('.cw'))) { return; }
    wheel.classList.remove('on');
  }, true);

  // 有未导出的批注时提示一次（浏览器只显示通用文案，无法自定义）
  window.addEventListener('beforeunload', function (e) {
    if (!countAnnos() || JSON.stringify(ANNOS) === SAVED_JSON) { return; }
    e.preventDefault();
    e.returnValue = '';
    return '';
  });

  // 批注导出成 PDF 时用同一套 drawItem 在离屏画布上重绘，保证与网页所见一致
  window.LB_SNAPSHOT = function (items, W, H) {
    var c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(W));
    c.height = Math.max(1, Math.round(H));
    var g = c.getContext('2d');
    (items || []).forEach(function (it) { drawItem(g, it, c.width, c.height); });
    return c.toDataURL('image/png');
  };

  /* ------------------------------------------------ 启动 */
  buildSwatches();
  setShape('rect');
  paintThumbs();
  if (RESTORED) {
    // 等首屏缩略图画完再提示，否则提示会先出现、随后被 paintThumbs 覆盖掉
    setTimeout(function () {
      flash('已恢复本机草稿（' + RESTORED + ' 条批注），可继续编辑');
    }, 350);
  }
  window.addEventListener('load', function () { paintThumbs(); setTimeout(paintThumbs, 300); });
  setTimeout(paintThumbs, 100);
})();

</script>
"""
