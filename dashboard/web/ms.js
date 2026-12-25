/* 梅森交易体系 —— 看板前端（与量价时空模块共存，独立命名空间） */
'use strict';

(function () {
  const $ = (id) => document.getElementById(id);
  const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '—' : Number(v).toFixed(d);
  const pct = (v, d = 1) => (v === null || v === undefined) ? '—' : (v >= 0 ? '+' : '') + Number(v).toFixed(d) + '%';
  const tone = (v) => v > 0 ? 'up' : v < 0 ? 'down' : '';
  const esc = (s) => String(s === undefined || s === null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  const LF_TAB_KEY = 'lf_last_tab';
  // 功能开关：false = 隐藏该页签与该页相关入口（代码保留，改回 true 即恢复）
  // 开关来源：index.html 里的 html[data-hide="plan news"]（CSS 同步隐藏，JS 只做深链兜底）
  const HIDDEN = (document.documentElement.getAttribute('data-hide') || '')
    .split(/\s+/).filter(Boolean);
  const FEATURES = { plan: !HIDDEN.includes('plan'), news: !HIDDEN.includes('news') };

  const BUILD = '1127-1132';
  const ST = { view: 'timing', ov: null, sec: null, plan: null, stock: null, min: null, minAt: 0,
               auto: localStorage.getItem('ms_auto') !== '0', minTimer: null, minBusy: false,
               code: localStorage.getItem('ms_code') || '601985' };

  async function api(path, opts) {
    const r = await fetch(path, opts);
    const j = await r.json().catch(() => ({ ok: false, error: 'HTTP ' + r.status }));
    if (!j.ok) throw new Error(j.error || '接口异常');
    return j;
  }

  function toast(msg) {
    if (window.toast) window.toast(msg); else console.log(msg);
  }

  /* ------------------------------------------------ 模式切换 */
  function setSys(sys) {
    document.querySelectorAll('#sysSwitch button').forEach((b) => b.classList.toggle('active', b.dataset.sys === sys));
    const toMs = sys === 'ms';
    $('msRoot').classList.toggle('hidden', !toMs);
    $('tabsLf').classList.toggle('hidden', toMs);
    document.querySelectorAll('main > section.view').forEach((s) => {
      if (toMs) { s.classList.add('hidden'); s.classList.remove('active'); }
      else { s.classList.remove('hidden'); s.classList.remove('active'); }   // 全部解除隐藏，避免切回后空白
    });
    document.body.dataset.sys = sys;
    if (toMs) {
      localStorage.setItem('ms_sys', 'ms');
      showMs(ST.view);
      if (!ST.ov) loadOverview();
    } else {
      localStorage.setItem('ms_sys', 'lf');
      // 回到切走前的那个页签（默认单票分析），并把画布按当前宽度重绘
      let tab = localStorage.getItem(LF_TAB_KEY) || 'analysis';
      try { if (STATE.tab && document.getElementById('view-' + STATE.tab)) tab = STATE.tab; } catch (e) { /* noop */ }
      if (!document.getElementById('view-' + tab)) tab = 'analysis';
      if (window.switchTab) window.switchTab(tab);
      else document.getElementById('view-' + tab).classList.add('active');
      if (ST.tab && typeof STATE !== 'undefined' && STATE.data && tab === 'analysis' && window.drawChart) {
        requestAnimationFrame(() => { try { window.drawChart(STATE.data.ctx); } catch (e) { /* noop */ } });
      }
    }
  }

  function isDisabled(view) { return FEATURES[view] === false; }

  function applyFeatures() {
    Object.keys(FEATURES).forEach((v) => {
      if (FEATURES[v]) return;
      const nav = document.querySelector(`#msTabs button[data-ms="${v}"]`);
      if (nav) nav.classList.add('hidden');
      const sec = document.getElementById('msview-' + v);
      if (sec) sec.classList.add('hidden');
    });
    if (!FEATURES.plan) {
      const card = $('msMakePlanCard');
      if (card) card.classList.add('hidden');
    }
  }

  function showMs(view) {
    if (isDisabled(view)) view = 'timing';   // 深链兜底（plan / news 等被关掉的页）
    ST.view = view;
    document.querySelectorAll('#msTabs button').forEach((b) => b.classList.toggle('active', b.dataset.ms === view));
    document.querySelectorAll('.msview').forEach((s) => s.classList.toggle('active', s.id === 'msview-' + view));
    if (view === 'sectors' && !ST.sec) loadSectors();
    if (view === 'plan' && FEATURES.plan && !ST.plan) loadPlan();
    if (view === 'intraday' && !minFresh()) analyzeIntraday(ST.code, !!ST.min);
    if (window.MSOnView) { try { window.MSOnView(view); } catch (e) { /* noop */ } }
    if (view === 'timing' && !ST.ov) loadOverview();
  }

  /* ------------------------------------------------ 大盘时机 */
  async function loadOverview() {
    $('msTimingBody').innerHTML = '<div class="empty-note"><span class="loading"></span> 拉取指数行情…</div>';
    try {
      ST.ov = await api('/api/ms/overview');
      renderOverview();
      $('msStatus').textContent = `日内策略 · 数据 ${ST.ov.asof} · ${BUILD}`;
    } catch (e) {
      $('msTimingBody').innerHTML = `<div class="empty-note">取数失败：${esc(e.message)}</div>`;
    }
  }

  function pill(state) {
    const m = { '多头排列': ['good', '多头排列'], '空头排列': ['bad', '空头排列'],
                '均线粘合': ['warn', '均线粘合'], '缠绕': ['dim', '缠绕'] };
    const [cls, txt] = m[state] || ['dim', state || '—'];
    return `<span class="pill ${cls}">${esc(txt)}</span>`;
  }

  function renderOverview() {
    const d = ST.ov, v = d.verdict;
    const toneMap = { defense: 'bad', attack: 'good', probe: 'warn', wait: 'dim' };
    let html = `
      <div class="card msveto ${toneMap[v.level] || 'dim'}">
        <div class="msveto-main">
          <div class="msveto-title">${esc(v.text)}</div>
          <div class="empty-note" style="margin-top:6px">
            空头指数 ${v.down} / 多头指数 ${v.up} / 三天不新低确认 ${v.confirm} · 口径：03-timing.md + 10-ma-trend.md
          </div>
        </div>
        <button class="ghost" id="msRefreshOv">刷新</button>
      </div>
      <div class="card">
        <h3>指数均线三态 <span class="tag">5/10/20 均线 · 前复权日线</span></h3>
        <table class="mstable">
          <thead><tr><th>指数</th><th>收盘</th><th>今日</th><th>5日</th><th>20日</th><th>距MA20</th><th>均线</th><th>不新低</th></tr></thead>
          <tbody>`;
    for (const [name, s] of Object.entries(d.indices)) {
      html += `<tr>
        <td>${esc(name)}</td>
        <td class="mono">${fmt(s.close)}</td>
        <td class="mono ${tone(s.ret1)}">${pct(s.ret1, 2)}</td>
        <td class="mono ${tone(s.ret5)}">${pct(s.ret5, 2)}</td>
        <td class="mono ${tone(s.ret20)}">${pct(s.ret20, 2)}</td>
        <td class="mono ${tone(s.dist_ma20)}">${pct(s.dist_ma20)}</td>
        <td>${pill(s.state)}</td>
        <td class="mono">${s.no_new_low ? s.no_new_low + ' 天' : '—'}</td>
      </tr>`;
    }
    html += `</tbody></table>
      <div class="empty-note" style="margin-top:10px">
        体系口径：三大指数同时朝下 → 防守；出现三天不新低 → 只允许 1/6~1/5 试仓；均线联合朝上才进入波段级。
        单指数「不新低」= 连续收盘低点高于近 10 日低点。
      </div>
      <div class="card">
        <h3>关键位（否决线）<span class="tag">跌破即当日计划全部取消</span></h3>
        <div class="msstats">
          ${Object.entries(d.indices).map(([n, s]) => `
            <div><b class="mono">${fmt(s.swing_low)}</b><span>${esc(n)} · 近10日低点</span>
            <div class="empty-note">现价距此 ${s.close && s.swing_low ? pct((s.close / s.swing_low - 1) * 100) : '—'}</div></div>`).join('')}
        </div>
        <div class="empty-note" style="margin-top:10px">
          体系动作：任一指数跌破自己近 10 日低点 → 当天不进新仓；已持仓者按 04-stop-loss 先减仓控制回撤。
        </div>
      </div>`;
    $('msTimingBody').innerHTML = html;
    $('msRefreshOv').addEventListener('click', () => { ST.ov = null; loadOverview(); });
  }

  /* ------------------------------------------------ 板块 */
  async function loadSectors() {
    $('msSectorsBody').innerHTML = '<div class="empty-note"><span class="loading"></span> 拉取板块数据（首次约 10–20 秒）…</div>';
    try {
      ST.sec = await api('/api/ms/sectors');
      renderSectors();
    } catch (e) {
      $('msSectorsBody').innerHTML = `<div class="empty-note">取数失败：${esc(e.message)}</div>`;
    }
  }

  function renderSectors() {
    const d = ST.sec;
    const maxAbs = Math.max(...d.rows.map((r) => Math.abs(r.ret5 || 0)), 1);
    let html = `<div class="card">
      <h3>板块持续性 <span class="tag">按 5日 涨幅排序 · ${esc(d.asof)}${d.stale ? ' · 缓存' : ''}</span></h3>
      <table class="mstable">
        <thead><tr><th>板块</th><th>今日</th><th>5日</th><th>5日强度</th><th>60日</th><th>涨/跌</th><th>领涨</th></tr></thead><tbody>`;
    for (const r of d.rows) {
      const w = Math.round(Math.abs(r.ret5 || 0) / maxAbs * 100);
      html += `<tr>
        <td>${esc(r.name)}</td>
        <td class="mono ${tone(r.today)}">${pct(r.today, 2)}</td>
        <td class="mono ${tone(r.ret5)}">${pct(r.ret5, 2)}</td>
        <td><div class="bar"><i class="${r.ret5 >= 0 ? 'up' : 'down'}" style="width:${w}%"></i></div></td>
        <td class="mono ${tone(r.ret60)}">${pct(r.ret60, 1)}</td>
        <td class="mono">${r.up}/${r.dn}</td>
        <td>${esc(r.lead || '—')}</td>
      </tr>`;
    }
    html += `</tbody></table>
      <div class="empty-note" style="margin-top:10px">
        主线判定（02-mainline.md）：持续性 + 整体性（涨家数占比）+ 与大盘节奏一致。${esc(d.note || '')}
      </div></div>`;
    $('msSectorsBody').innerHTML = html;
  }

  /* ------------------------------------------------ 个股位置 */
  async function analyzeStock(code) {
    if (!code) return;
    $('msStockBody').innerHTML = '<div class="empty-note"><span class="loading"></span> 分析中…</div>';
    try {
      ST.stock = await api('/api/ms/stock?code=' + encodeURIComponent(code));
      ST.code = ST.stock.code;
      localStorage.setItem('ms_code', ST.code);
      renderStock();
    } catch (e) {
      $('msStockBody').innerHTML = `<div class="empty-note">分析失败：${esc(e.message)}</div>`;
    }
  }

  function renderStock() {
    const s = ST.stock;
    const toneCls = { good: 'good', warn: 'warn', bad: 'bad', dim: 'dim' }[s.tone] || 'dim';
    const sig = s.signals && s.signals.length
      ? s.signals.map((x) => `<li>${esc(x)}</li>`).join('')
      : '<li class="empty-note">暂无买点信号：不符合体系出手条件</li>';
    const html = `
      <div class="card">
        <div class="mshead">
          <div>
            <div class="title">${esc(s.name)} <span class="code">${esc(s.code)}</span></div>
            <div class="empty-note">数据 ${esc(s.date)} · 上证 20日 ${pct(s.index_ret20)}（${esc(s.index_state || '—')}）</div>
          </div>
          <div class="price mono">${fmt(s.close)}</div>
          <span class="pill ${toneCls}">${esc(s.zone)}</span>
        </div>
        <div class="msstats">
          <div><b>${pill(s.state)}</b><span>均线三态</span></div>
          <div><b class="mono ${tone(s.dist_ma20)}">${pct(s.dist_ma20)}</b><span>距 MA20</span></div>
          <div><b class="mono ${tone(s.ret5)}">${pct(s.ret5)}</b><span>5 日</span></div>
          <div><b class="mono ${tone(s.ret20)}">${pct(s.ret20)}</b><span>20 日</span></div>
          <div><b class="mono">${fmt(s.vol_ratio)}</b><span>量比</span></div>
          <div><b class="mono">${s.no_new_low} 天</b><span>不新低</span></div>
        </div>
      </div>
      <div class="grid2">
        <div class="card">
          <h3>买点信号 <span class="tag">三大买点 / 抄底结构</span></h3>
          <ul class="mslist">${sig}</ul>
          <div class="empty-note" style="margin-top:8px">
            双杀要求「大盘跌 + 个股跌」；当弱不弱要求大盘 20 日为负而个股为正。
          </div>
        </div>
        <div class="card">
          <h3>风险与仓位 <span class="tag">04-stop-loss · 05-position</span></h3>
          <div class="mskv">
            <div><span>止损位（结构位/-15% 取先到）</span><b class="mono">${fmt(s.stop)} <em class="${tone(s.stop_pct)}">${pct(s.stop_pct)}</em></b></div>
            <div><span>结构位（MA20）</span><b class="mono">${fmt(s.stop_struct)}</b></div>
            <div><span>-15% 定线</span><b class="mono">${fmt(s.stop_line)}</b></div>
            <div><span>建议仓位</span><b>${esc(s.cap)} <em class="empty-note">${esc(s.cap_note)}</em></b></div>
          </div>
        </div>
      </div>
      <div class="card">
        <h3>近 60 日走势 <span class="tag">收盘价</span></h3>
        <canvas id="msSpark" height="120"></canvas>
      </div>`;
    $('msStockBody').innerHTML = html;
    requestAnimationFrame(() => drawSpark(s.closes));
  }

  function drawSpark(vals) {
    const cv = $('msSpark');
    if (!cv || !vals || !vals.length) return;
    cv.style.width = '100%';
    const dpr = window.devicePixelRatio || 1;
    const w = cv.parentElement.clientWidth - 24 || 800, h = 120;
    cv.width = w * dpr; cv.height = h * dpr;
    const ctx = cv.getContext('2d');
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, w, h);
    const min = Math.min(...vals), max = Math.max(...vals);
    const x = (i) => 8 + i * (w - 16) / (vals.length - 1);
    const y = (v) => h - 12 - (v - min) / (max - min || 1) * (h - 24);
    ctx.beginPath();
    vals.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
    // A股口径：红涨绿跌
    ctx.strokeStyle = vals[vals.length - 1] >= vals[0] ? '#ff7b72' : '#3ddc97';
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.lineTo(x(vals.length - 1), h - 4); ctx.lineTo(x(0), h - 4); ctx.closePath();
    ctx.fillStyle = 'rgba(96,165,250,.10)'; ctx.fill();
  }

  /* ------------------------------------------------ 交易计划 */
  async function loadPlan() {
    $('msPlanBody').innerHTML = '<div class="empty-note"><span class="loading"></span> 读取计划…</div>';
    try {
      ST.plan = await api('/api/ms/plan');
      renderPlan();
    } catch (e) {
      $('msPlanBody').innerHTML = `<div class="empty-note">读取失败：${esc(e.message)}</div>`;
    }
  }

  function renderPlan() {
    const p = ST.plan;
    if (!p.rows || !p.rows.length) {
      $('msPlanBody').innerHTML = `<div class="card"><h3>交易计划</h3>
        <div class="empty-note">${esc(p.note || '还没有计划')}</div></div>`;
      return;
    }
    let html = `<div class="card"><h3>交易计划 <span class="tag">${p.rows.length} 条 · 触发器实时校验</span></h3>
      <table class="mstable"><thead><tr>
        <th>标的</th><th>性质</th><th>触发价</th><th>现价</th><th>仓位</th><th>止损</th><th>状态</th><th>来源</th><th></th>
      </tr></thead><tbody>`;
    for (const r of p.rows) {
      const t = { good: 'good', warn: 'warn', bad: 'bad', dim: 'dim' }[r.tone] || 'dim';
      if (r.id && r.id === ST.editingPlan) {
        const kinds = ['回踩', '双杀', '当弱不弱', '形态', '抄底', '条件单'];
        html += `<tr class="msedit">
          <td>${esc(r.name)} <span class="code">${esc(r.code)}</span></td>
          <td><select data-e="kind">${kinds.map((k) => `<option ${k === r.kind ? 'selected' : ''}>${k}</option>`).join('')}</select></td>
          <td><input data-e="trigger" class="mono" value="${esc(r.trigger_text || '')}" style="width:110px"></td>
          <td class="mono">${fmt(r.close)}</td>
          <td><input data-e="weight" class="mono" value="${esc(r.weight || '')}" style="width:64px"></td>
          <td><input data-e="stop" class="mono" value="${r.stop ?? ''}" style="width:80px"></td>
          <td><span class="pill ${t}">${esc(r.status || '—')}</span></td>
          <td class="empty-note">${esc(r.source || '')}</td>
          <td><button class="primary" data-e-save="${r.id}" style="padding:4px 10px;font-size:11.5px">保存</button>
              <button class="ghost" data-e-cancel="1" style="padding:4px 10px;font-size:11.5px">取消</button></td>
        </tr>
        <tr class="msedit"><td colspan="9"><input data-e="note" placeholder="备注" value="${esc(r.note || '')}" style="width:100%;max-width:none"></td></tr>`;
        continue;
      }
      html += `<tr>
        <td>${esc(r.name)} <span class="code">${esc(r.code)}</span></td>
        <td>${esc(r.kind || '—')}</td>
        <td class="mono">${esc(r.trigger_text || (r.trigger ? r.trigger.join('–') : '—'))}</td>
        <td class="mono">${fmt(r.close)}</td>
        <td class="mono">${esc(r.weight || '—')}</td>
        <td class="mono">${fmt(r.stop)}</td>
        <td><span class="pill ${t}">${esc(r.status || '—')}</span></td>
        <td class="empty-note">${esc(r.source || '')}</td>
        <td>${r.id ? `<button class="ghost" data-plan-edit="${r.id}">编辑</button> ` : ''}<button class="ghost" data-plan-del="${r.id || ''}" data-plan-code="${esc(r.code)}">删</button></td>
      </tr>`;
    }
    html += `</tbody></table>
      <div class="empty-note" style="margin-top:10px">
        规则：跌破止损 → 取消；进入触发区间 → 可试仓；高于触发价 → 等回踩，不追高（07-buy-points.md）。
        「手动」来自本页添加或个股页生成，「plans 文件」来自 plans/*.md。
      </div>
      <div style="margin-top:10px"><button class="ghost" id="msRefreshPlan">刷新</button></div></div>`;
    $('msPlanBody').innerHTML = html;
    $('msRefreshPlan').addEventListener('click', () => { ST.plan = null; loadPlan(); });
    $('msPlanBody').querySelectorAll('button[data-plan-edit]').forEach((b) => b.addEventListener('click', () => {
      ST.editingPlan = Number(b.dataset.planEdit);
      renderPlan();
    }));
    const cancelBtn = $('msPlanBody').querySelector('button[data-e-cancel]');
    if (cancelBtn) cancelBtn.addEventListener('click', () => { ST.editingPlan = null; renderPlan(); });
    const saveBtn = $('msPlanBody').querySelector('button[data-e-save]');
    if (saveBtn) saveBtn.addEventListener('click', async () => {
      const row = saveBtn.closest('tr');
      const noteRow = row.nextElementSibling;
      const val = (sel, root) => { const el = root.querySelector(sel); return el ? el.value : ''; };
      const body = {
        action: 'update', id: Number(saveBtn.dataset.eSave),
        kind: val('[data-e="kind"]', row),
        trigger: val('[data-e="trigger"]', row),
        weight: val('[data-e="weight"]', row),
        stop: val('[data-e="stop"]', row),
        note: val('[data-e="note"]', noteRow || row),
      };
      try {
        await api('/api/ms/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body) });
        ST.editingPlan = null; ST.plan = null; loadPlan();
        toast('已保存修改');
      } catch (e) { toast('保存失败：' + e.message); }
    });
    $('msPlanBody').querySelectorAll('button[data-plan-del]').forEach((b) => b.addEventListener('click', async () => {
      const id = b.dataset.planDel;
      const code = b.dataset.planCode;
      if (!confirm(`删除 ${code} 这条计划？`)) return;
      try {
        const body = id ? { action: 'del', id: Number(id) } : { action: 'del-md', code };
        const r = await api('/api/ms/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body) });
        ST.plan = null; loadPlan();
        toast(r.deleted_file ? `已删除 ${code}，md 文件已空并移除` : `已删除 ${code}`);
      } catch (e) { toast('删除失败：' + e.message); }
    }));
  }

  async function addPlanFromForm() {
    const code = ($('plCode').value || '').trim();
    if (!code) return toast('先填代码');
    const raw = ($('plTrigger').value || '').trim();
    const m = raw.match(/(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)/);
    const trigger = m ? [parseFloat(m[1]), parseFloat(m[2])]
      : raw ? [parseFloat(raw), parseFloat(raw)] : null;
    try {
      await api('/api/ms/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          code, kind: $('plKind').value, trigger,
          weight: ($('plWeight').value || '') + '%',
          stop: $('plStop').value || null, note: ($('plNote').value || '').trim(),
        }) });
      $('plCode').value = ''; $('plTrigger').value = ''; $('plStop').value = ''; $('plNote').value = '';
      ST.plan = null; loadPlan();
      toast('已添加计划');
    } catch (e) { toast('添加失败：' + e.message); }
  }

  /* ------------------------------------------------ 日内做T */
  // 自动刷新：数据是 1 分钟分时、服务端缓存 60 秒，所以 60 秒一次最合适；
  // 只在交易时段、页面可见、且停留在做T页时刷新，避免把行情源刷成限流。
  const MIN_TTL = 60000;
  // A 股 09:30–11:30 / 13:00–15:00；港股 09:30–12:00 / 13:00–16:00（香港与北京同时区）
  const TRADING_WINDOWS_A = [[925, 1135], [1255, 1505]];
  const TRADING_WINDOWS_HK = [[925, 1205], [1255, 1610]];

  const isHkCode = (c) => /^hk/i.test(String(c || '')) || /^0\d{4}$/.test(String(c || ''));

  function inTradingWindow(d = new Date()) {
    const day = d.getDay();
    if (day === 0 || day === 6) return false;            // 周末不开盘
    const hm = d.getHours() * 100 + d.getMinutes();
    const win = isHkCode(ST.code) ? TRADING_WINDOWS_HK : TRADING_WINDOWS_A;
    return win.some(([a, b]) => hm >= a && hm <= b);
  }

  function minFresh() {
    return !!ST.min && (Date.now() - ST.minAt) < MIN_TTL;
  }

  function tickIntraday() {
    if (ST.view !== 'intraday' || document.hidden) return;
    if (!ST.auto || !inTradingWindow() || minFresh()) return;
    analyzeIntraday(ST.code, true);
  }

  function startIntradayTimer() {
    if (ST.minTimer) return;
    ST.minTimer = setInterval(tickIntraday, 20000);      // 每 20s 探一次，实际受 60s 新鲜度约束
  }

  async function analyzeIntraday(code, silent) {
    if (!code || ST.minBusy) return;          // 冷缓存首次可能要 30s+，避免定时器叠着发请求
    ST.minBusy = true;
    if (!silent) $('msTBody').innerHTML = '<div class="empty-note"><span class="loading"></span> 拉取分时…</div>';
    try {
      const d = await api('/api/ms/intraday?code=' + encodeURIComponent(code));
      ST.min = d;
      ST.minAt = Date.now();
      ST.code = d.code;
      localStorage.setItem('ms_code', ST.code);
      renderIntraday();
    } catch (e) {
      if (silent) {
        const el = $('msTStamp');
        if (el) el.textContent = '刷新失败，稍后重试';
      } else {
        $('msTBody').innerHTML = `<div class="empty-note">取数失败：${esc(e.message)}</div>`;
      }
    } finally {
      ST.minBusy = false;
    }
  }

  function renderIntraday() {
    const d = ST.min;
    const stampEl = $('msTStamp');
    if (stampEl) {
      const ds = String(d.date || '');
      const pts = d.points || [];
      const t = pts.length ? String(pts[pts.length - 1].t).padStart(4, '0') : '';
      const when = (ds.length === 8 ? `${ds.slice(4, 6)}-${ds.slice(6, 8)} ` : '')
        + (t ? `${t.slice(0, 2)}:${t.slice(2)}` : '—');
      stampEl.textContent = '最后更新 ' + when;
    }
    const scoreTone = d.score >= 2 ? 'good' : d.score === 1 ? 'warn' : 'bad';
    const early = d.early;
    const earlyTxt = early
      ? `早盘最低 ${early.stock_pct}% / 大盘 ${early.index_pct === null ? '—' : early.index_pct + '%'} → `
        + (early.ok ? '<b class="up">满足「早盘双杀」做T式加仓前置</b>' : '<b class="down">不满足双杀条件</b>')
      : '无早盘数据';
    const ptMap = new Map((d.points || []).map((p) => [p.t, p]));
    const levels = d.levels || [];
    const nearest = (price) => {
      let best = null;
      levels.forEach((lv) => {
        if (lv.price > price) return;            // 只看下方支撑
        const dist = (price / lv.price - 1) * 100;
        if (!best || dist < best.dist) best = { name: lv.name, price: lv.price, dist };
      });
      return best;
    };
    const topRows = (d.topT || []).map((c) => {
      const hot = Math.abs(c.chg) >= 1;
      const cls = hot ? `hot ${c.chg >= 0 ? 'hot-up' : 'hot-down'}` : '';
      const pt = ptMap.get(c.t);
      const devAvg = pt && pt.avg ? (c.price / pt.avg - 1) * 100 : null;
      const sup = nearest(c.price);
      return `
      <tr class="${cls}">
        <td class="mono">${c.t.slice(0, 2)}:${c.t.slice(2)}</td>
        <td class="mono ${c.chg >= 0 ? 'up' : 'down'}">${fmt(c.price)}</td>
        <td class="mono ${c.chg >= 0 ? 'up' : 'down'}">${c.chg >= 0 ? '+' : ''}${c.chg}%</td>
        <td class="mono">${c.vmul}×</td>
        <td class="mono ${devAvg === null ? '' : devAvg >= 0 ? 'up' : 'down'}">${
          devAvg === null ? '—' : (devAvg >= 0 ? '+' : '') + devAvg.toFixed(2) + '%'}</td>
        <td class="mono ${(c.index_pct || 0) >= 0 ? 'up' : 'down'}">${c.index_pct === null ? '—' : c.index_pct + '%'}</td>
        <td>${sup ? `<span class="empty-note">${esc(sup.name)} −${sup.dist.toFixed(1)}%</span>` : '—'}</td>
        <td>${c.dir === 'down'
          ? (c.index_pct !== null && c.index_pct <= -0.3 ? '<span class="pill good">正T买点候选</span>' : '<span class="pill bad">独立杀跌·不做</span>')
          : '<span class="pill warn">T 出参考</span>'}</td>
      </tr>`;
    }).join('');
    const sigRows = (d.signals || []).slice(-12).reverse().map((s) => `
      <li><span class="mono">${s.t.slice(0, 2)}:${s.t.slice(2)}</span>
      <span class="mono" style="color:var(--gold)">${fmt(s.price)}</span>
      <span class="pill ${s.tone}">${esc(s.kind)}</span> ${esc(s.text)}</li>`).join('')
      || '<li class="empty-note">今日没有触发急涨急跌类信号（振幅太小或没放量）</li>';

    const nearestBelow = nearest(d.last);
    // 「最强 T 机会」的筛选规则来自后端，标签和空态都按实际门槛写，避免口径漂移
    const rule = d.topT_rule || {};
    const topTag = `|涨跌| × 量能倍数 · 门槛 |涨跌| ≥ ${rule.min_chg ?? 0.5}%`
      + `（或 ≥ ${(rule.min_chg ?? 0.5) / 2}% 且量比 ≥ ${rule.min_vmul ?? 2}）`
      + ` · 每 ${rule.bucket_min ?? 20} 分钟取最强一个（相邻至少隔 ${rule.min_gap ?? 5} 分钟）`
      + ` · 最多 ${rule.max ?? 12} 个`;
    const topEmpty = `今天没有达到门槛的 T 机会：门槛是分钟涨跌 ≥ ${rule.min_chg ?? 0.5}%`
      + `（或 ≥ ${(rule.min_chg ?? 0.5) / 2}% 且量比 ≥ ${rule.min_vmul ?? 2}）。`
      + '振幅小、量能跟不上就没有可做的 T，硬做是给手续费打工。';
    const levelRows = levels.map((lv) => {
      const isSup = lv.side === 'support';
      const thin = Math.abs(lv.dist) <= 0.5;
      const meaning = isSup
        ? (thin ? '贴住支撑，跌破即失效' : '回踩这里是接回位置')
        : (thin ? '贴住压力，冲不过就T出' : '反弹到这里考虑T出');
      return `<tr${thin ? ' class="atlevel"' : ''}>
        <td>${esc(lv.name)}</td>
        <td class="mono">${fmt(lv.price)}</td>
        <td class="mono ${lv.dist >= 0 ? 'up' : 'down'}">${lv.dist >= 0 ? '+' : ''}${fmt(lv.dist)}%</td>
        <td>${isSup ? '<span class="pill good">支撑</span>' : '<span class="pill warn">压力</span>'}</td>
        <td class="empty-note">${meaning}</td>
      </tr>`;
    }).join('') || '<tr><td colspan="5" class="empty-note">位阶数据不足（日线 MA 取不到）</td></tr>';

    $('msTBody').innerHTML = `
      <div class="card">
        <div class="mshead">
          <div><div class="title">${esc(d.name)} <span class="code">${esc(d.code)}</span></div>
            <div class="empty-note">${esc(d.date)} · 昨收 ${fmt(d.prev_close)} · 日线${esc(d.state)}</div></div>
          <div class="price mono">${fmt(d.last)}</div>
          <span class="pill ${d.chg >= 0 ? 'up' : 'down'}">${d.chg >= 0 ? '+' : ''}${d.chg}%</span>
        </div>
        <div class="msstats">
          <div><b class="mono">${fmt(d.amp)}%</b><span>日内振幅</span></div>
          <div><b class="mono">${fmt(d.amount_yi)} 亿${isHkCode(d.code) ? '港元' : ''}</b><span>成交额</span></div>
          <div><b class="mono">${d.range_pos}%</b><span>日内位置（0=最低）</span></div>
          <div><b class="mono">${fmt(d.high)}</b><span>日内最高</span></div>
          <div><b class="mono">${fmt(d.low)}</b><span>日内最低</span></div>
          <div><b><span class="pill ${scoreTone}">适合度 ${d.score}/3</span></b><span>波动+量能+趋势</span></div>
        </div>
      </div>
      ${posHtml(d)}
      <div class="card">
        <h3>分时走势 <span class="tag">红涨绿跌=价格 黄=均价 红绿柱=分钟量 紫=上证 白点=最强T机会（红圈急涨/绿圈急跌）</span></h3>
        <canvas id="msTChart" height="320" style="width:100%"></canvas>
      </div>
      <div class="card">
        <h3>支撑 · 压力位 <span class="tag">贴着位阶做T：跌破支撑不做多T</span></h3>
        <table class="mstable"><thead><tr><th>位阶</th><th>价格</th><th>距现价</th><th>性质</th><th>当下含义</th></tr></thead>
        <tbody>${levelRows}</tbody></table>
        <div class="empty-note" style="margin-top:8px">
          口径：分时均价（最贴身）+ MA5/10/20（10-ma-trend）+ 今日最低 + 昨收，价格过于接近的位阶自动合并。
          现价 ${fmt(d.last)}，最近的支撑是${nearestBelow ? ` <b>${esc(nearestBelow.name)} ${fmt(nearestBelow.price)}（−${nearestBelow.dist.toFixed(1)}%）</b>` : '无（已跌破全部位阶）'}。
        </div>
      </div>
      <div class="grid2">
        <div class="card">
          <h3>当日最强 T 机会 <span class="tag">${topTag}</span></h3>
          <table class="mstable" id="msTopT"><thead><tr><th>时间</th><th>价格</th><th>分钟涨跌</th><th>量比</th><th>距均价</th><th>大盘</th><th>下方支撑</th><th>判定</th></tr></thead>
          <tbody>${topRows || `<tr><td colspan="8" class="empty-note">${topEmpty}</td></tr>`}</tbody></table>
          <div class="empty-note" style="margin-top:8px">${earlyTxt}</div>
        </div>
        <div class="card">
          <h3>信号时间轴 <span class="tag">最近 12 条</span></h3>
          <ul class="mslist">${sigRows}</ul>
        </div>
      </div>
      <div class="card">
        <h3>做T规则 <span class="tag">11-intraday.md</span></h3>
        <div class="mskv">
          <div><span>正T / 反T</span><b>先买后卖 / 先卖后买（建议只做正T）</b></div>
          <div><span>急跌买点</span><b>放量急跌 + 大盘同步杀跌（双跌）才做</b></div>
          <div><span>急涨卖点</span><b>放量急涨、偏离均价 ≥1.5% 出</b></div>
          <div><span>做T式加仓</span><b>当日 T 盈利 ≥2% 才把买入部分转为加仓</b></div>
          <div><span>纪律</span><b>当日 T 错也要平仓；单笔不超过 3 分钟</b></div>
        </div>
      </div>`;
    requestAnimationFrame(() => drawIntraday(d));
    bindTCalc(d);
  }

  function posHtml(d) {
    const p = d.position;
    if (!p) {
      return `<div class="card"><h3>持仓打通 <span class="tag">做T需要底仓</span></h3>
        <div class="empty-note">这只票不在持仓表里。先到「量价时空 → 持仓管理」建仓（填成本/仓位/股数），
        做T页才能算「T 后成本」与「可用T仓」。</div></div>`;
    }
    const loss = (p.pl_pct || 0) < 0;
    const warn = loss
      ? '<b class="down">浮亏中：按 04/06 只允许「当日平T」，禁止做T式加仓（亏损标的不加仓）</b>'
      : (d.state === '多头排列'
          ? '<b class="up">浮盈 + 日线多头：满足做T式加仓的仓位前提（还需当日T盈利≥2%）</b>'
          : `<b class="warn">日线${esc(d.state)}：只做小仓T，不加仓</b>`);
    return `<div class="card">
      <h3>持仓 + T 计划 <span class="tag">底仓 × T 仓比例 → T 后成本</span></h3>
      <div class="msstats">
        <div><b class="mono">${fmt(p.cost)}</b><span>底仓成本</span></div>
        <div><b class="mono">${p.shares || '—'}</b><span>持股数</span></div>
        <div><b class="mono ${(p.pl_pct || 0) >= 0 ? 'up' : 'down'}">${p.pl_pct === null ? '—' : (p.pl_pct >= 0 ? '+' : '') + p.pl_pct + '%'}</b><span>浮动盈亏</span></div>
        <div><b class="mono">${fmt(p.entry_stop)}</b><span>止损位（锁定）</span></div>
        <div><b class="mono ${(p.dist_stop || 0) >= 0 ? 'up' : 'down'}">${p.dist_stop === null ? '—' : p.dist_stop + '%'}</b><span>距止损</span></div>
        <div><b>${esc(p.weight || '—')}%</b><span>仓位</span></div>
      </div>
      <div class="mscalc">
        <label>T 仓比例
          <select id="msTRatio">
            <option value="0.1">10%（保守）</option>
            <option value="0.2" selected>20%（常规）</option>
            <option value="0.3">30%（激进）</option>
            <option value="0.5">50%（半仓滚动）</option>
          </select></label>
        <label>T 买价 <input id="msTBuy" class="mono" value="${fmt(d.last)}"></label>
        <label>T 卖价 <input id="msTSell" class="mono" value="${fmt(d.last * 1.012)}"></label>
      </div>
      ${p.shares ? '' : '<div class="empty-note" style="margin-top:10px">⚠️ 这条持仓没有股数，T 仓算不出来：去「量价时空 → 持仓管理」补上持股数即可。</div>'}
      <div class="mskv" style="margin-top:10px">
        <div><span>可T股数（100 股整数倍）</span><b class="mono" id="msTShares">—</b></div>
        <div><span>占用资金</span><b class="mono" id="msTAmt">—</b></div>
        <div><span>毛收益（卖-买，未计费用）</span><b class="mono" id="msTProfit">—</b></div>
        <div><span>情形 A：当日平T → 摊薄后成本</span><b class="mono" id="msTCostA">—</b></div>
        <div><span>情形 B：转加仓 → 新成本 / 新仓位</span><b class="mono" id="msTCostB">—</b></div>
      </div>
      <div class="empty-note" style="margin-top:10px">${warn}</div>
      <div class="empty-note">规则：当日 T 成 → 可留作加仓（需盈利≥2% 且日线多头）；当日 T 错 → 无论盈亏都平掉；
      单笔不超过 3 分钟（11-intraday.md）。</div>
    </div>`;
  }

  function bindTCalc(d) {
    const p = d.position;
    if (!p || !p.shares) return;
    const calc = () => {
      const ratio = parseFloat($('msTRatio').value);
      const buy = parseFloat($('msTBuy').value);
      const sell = parseFloat($('msTSell').value);
      if (!(buy > 0) || !(sell > 0)) return;
      const lots = Math.floor(p.shares * ratio / 100) * 100;
      if (lots <= 0) { $('msTShares').textContent = '底仓太小，做T不经济'; return; }
      const amt = lots * buy;
      const profit = lots * (sell - buy);
      const costA = p.cost - profit / p.shares;
      const costB = (p.cost * p.shares + buy * lots) / (p.shares + lots);
      const pctA = (costA / p.cost - 1) * 100;
      const pctB = (costB / p.cost - 1) * 100;
      $('msTShares').textContent = lots.toLocaleString() + ' 股';
      $('msTAmt').textContent = (amt / 1e4).toFixed(2) + ' 万';
      $('msTProfit').textContent = (profit >= 0 ? '+' : '') + profit.toFixed(0) + ' 元（'
        + (profit / amt * 100).toFixed(2) + '%）';
      $('msTCostA').innerHTML = `${costA.toFixed(3)} <em class="${pctA <= 0 ? 'up' : 'down'}">${pctA.toFixed(2)}%</em>`;
      $('msTCostB').innerHTML = `${costB.toFixed(3)} <em class="${pctB <= 0 ? 'up' : 'down'}">${pctB.toFixed(2)}%</em> / ${p.shares + lots} 股`;
    };
    ['msTRatio', 'msTBuy', 'msTSell'].forEach((id) => $(id).addEventListener('input', calc));
    calc();
  }

  function drawIntraday(d) {
    const cv = $('msTChart');
    if (!cv) return;
    const pts = d.points || [], idx = d.index || [];
    if (pts.length < 2) return;
    const dpr = window.devicePixelRatio || 1;
    // 手机上卡片更窄：图例/时间轴会挤，改按视口比例给高度
    const narrow = (cv.parentElement.clientWidth || 900) < 560;
    const w = cv.parentElement.clientWidth - (narrow ? 12 : 24) || 900;
    const H = narrow ? 260 : 340;
    const scale = H / 340;
    const priceH = 190 * scale, volTop = 200 * scale, volH = 48 * scale;
    const idxTop = 262 * scale, idxH = 48 * scale;
    cv.width = w * dpr; cv.height = H * dpr; cv.style.height = H + 'px';
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, H);

    const xs = (i) => 44 + i * (w - 92) / (pts.length - 1);
    const prices = pts.flatMap((p) => [p.price, p.avg]);
    const pmin = Math.min(...prices), pmax = Math.max(...prices), pad = (pmax - pmin) * 0.12 || 0.01;
    const ps = (v) => priceH - 10 - (v - pmin + pad) / (pmax - pmin + pad * 2) * (priceH - 20);

    // 网格 + 刻度
    ctx.strokeStyle = '#1b2237'; ctx.fillStyle = '#7c8ab0'; ctx.font = '10px monospace';
    for (let k = 0; k <= 2; k++) {
      const v = pmin - pad + (pmax - pmin + pad * 2) * k / 2, y = ps(v);
      ctx.beginPath(); ctx.moveTo(44, y); ctx.lineTo(w - 48, y); ctx.stroke();
      ctx.fillText(v.toFixed(2), 4, y + 3);
    }

    // 成交量柱
    const vmax = Math.max(...pts.map((p) => p.vol), 1);
    pts.forEach((p, i) => {
      const h = p.vol / vmax * volH;
      // A股口径：红涨绿跌（红 = 比上一分钟高）
      ctx.fillStyle = p.price >= (pts[i - 1] ? pts[i - 1].price : d.prev_close)
        ? 'rgba(240,68,56,.65)' : 'rgba(18,183,106,.65)';
      ctx.fillRect(xs(i) - 0.8, volTop + volH - h, Math.max(1.6, (w - 92) / pts.length * 0.8), h);
    });

    // 大盘涨跌（紫线）
    if (idx.length) {
      const maxAbs = Math.max(...idx.map((p) => Math.abs(p.pct)), 0.5);
      const iy = (v) => idxTop + idxH / 2 - v / maxAbs * (idxH / 2 - 3);
      ctx.strokeStyle = '#a78bfa'; ctx.lineWidth = 1.2; ctx.beginPath();
      idx.forEach((p, i) => (i ? ctx.lineTo(xs(i), iy(p.pct)) : ctx.moveTo(xs(i), iy(p.pct))));
      ctx.stroke();
      ctx.setLineDash([2, 3]); ctx.strokeStyle = '#2a3350'; ctx.beginPath();
      ctx.moveTo(44, iy(0)); ctx.lineTo(w - 48, iy(0)); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = '#a78bfa';
      const lastPct = idx[idx.length - 1].pct;
      ctx.fillText(`上证 ${lastPct >= 0 ? '+' : ''}${lastPct.toFixed(2)}%`, w - 92, idxTop + 10);
      ctx.fillStyle = '#7c8ab0';
      ctx.fillText(`${(-maxAbs).toFixed(1)}%`, 4, idxTop + idxH - 4);
      ctx.fillText(`+${maxAbs.toFixed(1)}%`, 4, idxTop + 8);
    }

    // 支撑 / 压力位：只画落在价格区间的线，避免把图压扁
    const lvIn = (d.levels || []).filter((lv) => lv.price >= pmin - pad && lv.price <= pmax + pad);
    lvIn.forEach((lv) => {
      const y = ps(lv.price);
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = lv.side === 'support' ? 'rgba(61,220,151,.45)' : 'rgba(240,68,56,.45)';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(44, y); ctx.lineTo(w - 48, y); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = lv.side === 'support' ? 'rgba(61,220,151,.85)' : 'rgba(255,138,128,.9)';
      ctx.font = '10px monospace';
      ctx.fillText(`${lv.name} ${lv.price}`, w - 92, y - 3);
    });

    // 均价线
    ctx.strokeStyle = '#f6c85f'; ctx.lineWidth = 1.2; ctx.beginPath();
    pts.forEach((p, i) => (i ? ctx.lineTo(xs(i), ps(p.avg)) : ctx.moveTo(xs(i), ps(p.avg))));
    ctx.stroke();

    // 价格线：A股口径红涨绿跌
    const up = d.last >= d.prev_close;
    ctx.strokeStyle = up ? '#ff7b72' : '#3ddc97'; ctx.lineWidth = 1.8; ctx.beginPath();
    pts.forEach((p, i) => (i ? ctx.lineTo(xs(i), ps(p.price)) : ctx.moveTo(xs(i), ps(p.price))));
    ctx.stroke();

    // 标记最强 T 机会：深色外环兜边 + 白色实心 + 方向色描边
    // 之前用红/绿实心圆，和红/绿价格线同色，点埋在线上看不出来。
    // 白心负责「跳出来」，深色外环负责和底下的价格线/量柱切开，
    // 方向色描边负责「是急涨还是急跌」，三层各管一件事。
    (d.topT || []).forEach((c) => {
      const i = pts.findIndex((p) => p.t === c.t);
      if (i < 0) return;
      const cx = xs(i), cy = ps(c.price);
      // 1) 深色外环：紧贴彩色描边外侧，避免点和自己压住的那条线糊在一起
      ctx.beginPath(); ctx.arc(cx, cy, 5.7, 0, Math.PI * 2);
      ctx.lineWidth = 1.4; ctx.strokeStyle = 'rgba(9,13,24,.92)'; ctx.stroke();
      // 2) 白心
      ctx.beginPath(); ctx.arc(cx, cy, 4.4, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff'; ctx.fill();
      // 3) 方向色描边：红圈=急涨T出，绿圈=急跌正T
      ctx.lineWidth = 2;
      ctx.strokeStyle = c.dir === 'down' ? '#3ddc97' : '#f04438';
      ctx.stroke();
    });

    // 时间轴
    ctx.fillStyle = '#7c8ab0';
    ['0930', '1030', '1130', '1400', '1500'].forEach((t) => {
      const i = pts.findIndex((p) => p.t === t);
      if (i >= 0) ctx.fillText(t.slice(0, 2) + ':' + t.slice(2), xs(i) - 14, H - 6);
    });
  }

  /* ------------------------------------------------ 自检清单 */
  const CHECKS = [
    ['时机', ['大盘处于下跌/震荡/上涨？我是否说清了取的是哪一段势能',
              '三大指数是否同时朝上？不是的话，总仓是否 ≤ 35%',
              '是否出现「三天不新低」或「均线联合朝上」']],
    ['方向', ['是主线还是题材？BEAT 四要素成立几条',
              '板块处于主升/盘整/回落段？',
              '买的是龙头还是跟风？回落段之后不做']],
    ['位置', ['命中哪类买点：双杀 / 当弱不弱 / 回踩 / 形态',
              '5/10/20 均线是朝上、缠绕还是朝下？朝下不做',
              '周线级别确认过吗']],
    ['风险', ['定线止损（-15%）写下来了吗',
              '定量止损额 = 手笔×15% 算了吗',
              '持仓只数是否超上限（100万内≤3只）',
              '这是试仓还是盈利加仓？加的是盈利标的吗']],
    ['层次感', ['这笔操作是否违反纪律',
               '不处理会破坏账户全红吗',
               '我的主观看法是否在推翻上面两条']],
  ];

  function renderChecklist() {
    const saved = JSON.parse(localStorage.getItem('ms_checks') || '{}');
    let html = '';
    for (const [group, items] of CHECKS) {
      html += `<div class="card"><h3>${esc(group)}</h3><ul class="mscheck">`;
      items.forEach((it, i) => {
        const id = group + '-' + i;
        html += `<li><label><input type="checkbox" data-ck="${esc(id)}" ${saved[id] ? 'checked' : ''}> ${esc(it)}</label></li>`;
      });
      html += '</ul></div>';
    }
    const total = CHECKS.reduce((n, g) => n + g[1].length, 0);
    const done = Object.values(saved).filter(Boolean).length;
    $('msCheckBody').innerHTML = `<div class="card msveto ${done === total ? 'good' : 'dim'}">
        <div class="msveto-main"><div class="msveto-title">自检完成 ${done}/${total}</div>
        <div class="empty-note">全部勾选才允许下单（15-checklist.md）；未勾选的项就是你不敢下单的原因</div></div>
        <button class="ghost" id="msResetCk">重置</button></div>` + html;
    $('msCheckBody').querySelectorAll('input[data-ck]').forEach((el) => {
      el.addEventListener('change', () => {
        const cur = JSON.parse(localStorage.getItem('ms_checks') || '{}');
        cur[el.dataset.ck] = el.checked;
        localStorage.setItem('ms_checks', JSON.stringify(cur));
        const n = Object.values(cur).filter(Boolean).length;
        $('msCheckBody').querySelector('.msveto-title').textContent = `自检完成 ${n}/${total}`;
      });
    });
    $('msResetCk').addEventListener('click', () => {
      localStorage.removeItem('ms_checks'); renderChecklist();
    });
  }

  window.msSetSys = setSys;   // 便于调试与冒烟测试
  window.MS = { api, $, esc, fmt, pct, toast, state: ST, drawSpark };

  /* ------------------------------------------------ 初始化 */
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('#sysSwitch button').forEach((b) =>
      b.addEventListener('click', () => setSys(b.dataset.sys)));
    document.querySelectorAll('#msTabs button').forEach((b) =>
      b.addEventListener('click', () => showMs(b.dataset.ms)));
    document.querySelectorAll('#tabsLf button').forEach((b) =>
      b.addEventListener('click', () => localStorage.setItem(LF_TAB_KEY, b.dataset.view)));
    $('msGoBtn').addEventListener('click', () => analyzeStock($('msCode').value.trim()));
    $('msCode').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('msGoBtn').click(); });
    $('msCode').value = ST.code;
    $('msTCode').value = ST.code;
    $('msTGo').addEventListener('click', () => analyzeIntraday(($('msTCode').value.trim() || ST.code)));
    $('msTRefresh').addEventListener('click', () => analyzeIntraday(ST.code, true));
    const autoBox = $('msTAuto');
    if (autoBox) {
      autoBox.checked = ST.auto;
      autoBox.addEventListener('change', () => {
        ST.auto = autoBox.checked;
        localStorage.setItem('ms_auto', ST.auto ? '1' : '0');
        if (ST.auto && ST.view === 'intraday') analyzeIntraday(ST.code, true);
        toast(ST.auto ? '自动刷新已开启（盘中每 60 秒）' : '自动刷新已关闭');
      });
    }
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && ST.view === 'intraday') analyzeIntraday(ST.code, true);
    });
    startIntradayTimer();
    $('plAdd').addEventListener('click', addPlanFromForm);
    $('msTCode').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('msTGo').click(); });
    renderChecklist();
    applyFeatures();
    const qp = new URLSearchParams(location.search);
    const sys = qp.get('sys') || localStorage.getItem('ms_sys');
    const view = qp.get('view');
    if (qp.get('code')) { ST.code = qp.get('code'); localStorage.setItem('ms_code', ST.code); }
    if (qp.get('edit')) ST.editingPlan = Number(qp.get('edit'));   // 深链直达编辑态
    if (view) ST.view = view;
    if (sys === 'ms') setSys('ms');
    if (view === 'intraday') {
      const c0 = qp.get('code') || ST.code;
      $('msTCode').value = c0;
      analyzeIntraday(c0);
    } else if (view === 'stock' || qp.get('code')) {
      const c = qp.get('code') || ST.code;
      $('msCode').value = c;
      analyzeStock(c);
    }
    window.addEventListener('resize', () => {
    if (ST.stock) drawSpark(ST.stock.closes);
    if (ST.min && ST.view === 'intraday') drawIntraday(ST.min);   // 手机横竖屏切换后重画
  });
  });
})();
