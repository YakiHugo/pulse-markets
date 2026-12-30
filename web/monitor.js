// 行情和快讯均为外部数据。仅渲染转义后的文本和经过校验的链接。
"use strict";
const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const esc = text => String(text ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);
const external = (url, text) => /^https:\/\/(finance\.yahoo\.com|data\.bls\.gov|eqn\.news|wallstreetcn\.com|fred\.stlouisfed\.org)\//.test(url)
  ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)} ↗</a>` : esc(text);
const paths = {
  archive:"M3 4h18v4H3zM5 8v12h14V8m-9 5h4",
  sectors:"M3 4h8v16H3zM14 4h7v6h-7zM14 13h7v7h-7z",
  bell:"M5 10a7 7 0 0 1 14 0c0 5 2 5 2 7H3c0-2 2-2 2-7Zm5 10a2.5 2.5 0 0 0 4 0",
  calendar:"M4 5h16v16H4zM4 10h16M8 3v4M16 3v4M8 14h2M14 14h2M8 17h2",
  refresh:"M20 10a8.1 8.1 0 0 0-14-3L3 10m0-6v6h6M4 14a8.1 8.1 0 0 0 14 3l3-3m-6 0h6v6",
  settings:"M4 7h3m4 0h9M4 17h9m4 0h3M7 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0M13 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  star:"M12 2.8 14.9 9l6.9.9-5 4.8 1.2 6.6-6-3.2-6 3.2 1.2-6.6-5-4.8L9.1 9Z",
  rss:"M4 5a15 15 0 0 1 15 15M4 11a9 9 0 0 1 9 9M4 18a1.1 1.1 0 1 0 2.2 0A1.1 1.1 0 1 0 4 18",
  bookmark:"M6 3h12v18l-6-4-6 4z", check:"M4 12l5 5L20 6",
  bolt:"M14 2 4 14h7l-1 8 10-13h-7Z",
  plus:"M5 12h14M12 5v14", x:"M6 6l12 12M18 6 6 18",
  search:"M3.5 10.5a7 7 0 1 0 14 0 7 7 0 1 0-14 0M16 16l5 5",
  line:"M3 18 9 11l4 3 8-10", candles:"M5 13v8m0-18v4M3 7h4v6H3zM12 9v10m0-17v2m-2 0h4v5h-4zM19 18v4m0-16v5m-2 0h4v7h-4z",
  expand:"M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5", collapse:"M9 4v5H4m11-5v5h5M4 15h5v5m6 0v-5h5",
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
all("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));

const live = location.protocol !== "file:";
const boot = window.marketData || {defaults:[], macro:{}, limit:24};
const specs = boot.macro;
const read = (key, fallback) => {
  try { return JSON.parse(localStorage.getItem("pulse."+key)) ?? fallback; }
  catch { return fallback; }
};
function save(key, value) {
  try { localStorage.setItem("pulse."+key, JSON.stringify(value)); }
  catch { toast("浏览器未允许保存，本次设置仅在当前页面生效"); }
}
let watch = live ? read("watch", boot.defaults) : boot.defaults;
let stocks = boot.stocks || [];
let series = boot.series || {};
let news = boot.news || {};
let current = watch[0] || Object.keys(specs)[0];
let view, category = "全部", range = 1, candles = false, sort = "", direction = -1;
let timer, toastTimer, busy = false;
const failed = new Set();
const cnTime = (date, full=false) => {
  if (!date) return "—";
  const stamp = new Date(new Date(date).getTime()+28800000).toISOString();
  return stamp.slice(full ? 0 : 5, full ? 19 : 16).replace("T"," ");
};
const short = v => cnTime(v, true).slice(11);
const fmt = (n, digits=2) => Number.isFinite(n) ? n.toLocaleString("en-US", {
  minimumFractionDigits:digits, maximumFractionDigits:digits
}) : "—";
const signed = (n, suffix="%", digits=2) => Number.isFinite(n) ? (n>0 ? "+" : "")+fmt(n,digits)+suffix : "—";
const tone = n => n>0 ? "up" : n<0 ? "down" : "flat";
const amount = v => !Number.isFinite(v) ? "—" : v>=1e8 ? fmt(v/1e8)+"亿" : v>=1e4 ? fmt(v/1e4,1)+"万" : fmt(v,0);
const active = test => test ? "active" : "";
const marketName = {US:"美股", CN:"A 股", HK:"港股"};
const stale = (time, days=4) => !time || Date.now()-Date.parse(time)>days*86400000;
const digits = s => s.market === "HK" || Math.abs(s.price*100-Math.round(s.price*100))>1e-6 ? 3 : 2;
const last = points => points.at(-1)?.[1];
const macroIds = Object.keys(specs);
const macroNames = { us10y:"美债 10 年期收益率", wti:"WTI 原油", usdcny:"美元 / 人民币" };

function toast(text, undo) {
  clearTimeout(toastTimer);
  $("toast").hidden = false;
  $("toast").textContent = text;
  if (undo) {
    const button = document.createElement("button");
    button.textContent = "撤销";
    button.onclick = () => { undo(); $("toast").hidden = true; };
    $("toast").append(button);
  }
  toastTimer = setTimeout(() => $("toast").hidden = true, undo ? 6000 : 3000);
}

// 日线按交易所日期合并，补入盘中的最新报价。缺历史时不模拟走势。
function bars(s) {
  const points = [...(s?.bars || [])];
  if (s?.time && points.length && s.time.slice(0,10) === points.at(-1)[0]) {
    const [day,,o,h,l,v] = points.at(-1);
    const open=s.open||o;
    points[points.length-1] = [day,s.price,open,Math.max(s.high||h,s.price,open),Math.min(s.low||l,s.price,open),v];
  }
  return points;
}
function spark(points, count=30) {
  if (!points || points.length < 2) return "";
  const values = points.slice(-count).map(p=>p[1]);
  const min = Math.min(...values), max = Math.max(...values);
  const path = values.map((v,i) => `${i*110/(values.length-1)},${max === min ? 16 : 29-(v-min)/(max-min)*26}`).join(" ");
  return `<svg class="spark" viewBox="0 0 110 32" preserveAspectRatio="none" aria-hidden="true">
    <polyline points="${path}" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>`;
}
function macroItem(key) {
  const spec = specs[key], stream = series[key], data = stream?.data, points = data?.points || [];
  const value = last(points), previous = points.at(-2)?.[1];
  const monthly = spec.frequency === "月", pct = spec.unit === "%";
  const diff = value-previous;
  const change = spec.unit==="bp" ? signed(diff," bp",0) : pct ? (monthly ? signed(diff," 个百分点",1) : signed(diff*100," bp",1))
    : signed(previous ? diff/Math.abs(previous)*100 : null);
  const date = points.at(-1)?.[0];
  const old = stream?.failed || failed.has("macro") || (date && stale(date, monthly ? 100 : 5));
  return { ...spec, ...data, key, monthly, points, value, change, color:tone(diff),
    date:date?.slice(0,monthly ? 7 : 10), old,
    formatted:fmt(value,spec.digits)+(pct && value!=null ? "%" : "") };
}
function renderMacro() {
  const metrics = macroIds.map(macroItem);
  $("macro").innerHTML = metrics.filter(m=>!m.monthly && m.unit!=="bp").map(m=>`
    <button class="metric ${active(m.key===current)}" data-focus="${m.key}" title="${esc(m.name)} · ${m.date || '暂无数据'} · ${esc(m.source)}">
      <span>${esc(macroNames[m.key] || m.name)}${m.old ? ' <em>旧</em>' : ""}</span>
      <strong>${m.formatted}</strong>
      <div class="${m.color}"><b>${m.change}</b>${spark(m.points)}</div>
    </button>`).join("");
  $("economy").innerHTML = `<div class="head"><h2>宏观指标</h2><small>变化对比上一有效观测值</small></div>`+
    metrics.map(m=>`<button data-focus="${m.key}" class="economic-row ${active(m.key===current)}">
      <span>${esc(m.name)}<small>${esc(m.unit)} · ${m.frequency}频</small></span>
      <strong>${m.formatted}</strong><span class="${m.color}">${m.change}</span>
      <span class="${m.color}">${spark(m.points)}</span><time>${m.old?"旧数据 ":""}${m.date||"—"}</time></button>`).join("");
}

function renderTable() {
  const pool = watch.map(symbol=>stocks.find(s=>s.symbol===symbol) || {symbol})
    .filter(s=>!$("market").value || s.market===$("market").value);
  const list=pool.map(s=>({...s,...dailySignals(s,failed.has("stocks"))}))
    .filter(s=>screenMatch(s,$("screen").value));
  const daily=list.filter(s=>Number.isFinite(s.distance));
  $("market-stats").textContent=`显示 ${list.length}/${pool.length} 只 · ${daily.length ? `${daily.filter(s=>s.distance>0).length}/${daily.length} 站上 MA50` : "MA50 暂无数据"}`;
  if (sort) list.sort((a,b)=>compareValues(a[sort],b[sort],direction));
  all("[data-sort]").forEach(b=> b.dataset.order = b.dataset.sort===sort ? direction===1 ? "↑" : "↓" : "↕");
  $("count").textContent = watch.length;
  $("rows").innerHTML = list.map(s=>{
    const old = s.failed || failed.has("stocks") || (s.price && stale(s.time));
    const cls = tone(s.change_pct), id=esc(s.symbol);
    return `<tr class="${active(current===s.symbol)}" data-focus="${id}">
      <td><button data-focus="${id}"><strong>${id}</strong><small>${esc(s.name || (old ? "暂无报价" : "获取中…"))}</small></button></td>
      <td>${fmt(s.price,digits(s))}${old && s.price ? ' <em>旧</em>' : ""}</td>
      <td><b class="delta ${cls}">${signed(s.change_pct)}</b></td>
      ${["ret5","ret20","distance"].map(key=>`<td class="research ${tone(s[key])}">${signed(s[key])}</td>`).join("")}
      <td class="wide ${s.rvol20>=1.5?"surge":""}" title="${esc(s.metrics?.note)}">${volumeLabel(s)}</td>
      <td class="wide" title="${esc(s.currency)}">${amount(s.turnover)}</td>
      <td class="${cls}">${spark(bars(s),20)}</td>
      <td class="wide"><time>${cnTime(s.time)}</time></td>
      <td>${live ? `<button data-remove="${id}" class="icon remove" aria-label="移除 ${id}" title="移出自选">${icon("x")}</button>` : ""}</td>
    </tr>`;
  }).join("");
  $("no-rows").hidden = list.length>0;
  $("no-rows").textContent = pool.length ? "没有符合筛选条件且日线有效的自选股" : watch.length ? "这个市场还没有自选股" : "添加股票代码，开始跟踪行情";
}

function renderFocus() {
  const isMacro = !!specs[current];
  document.querySelector(".stock-actions").hidden=isMacro || !current;
  const s = stocks.find(item=>item.symbol===current) || {};
  $("ticker-earnings").hidden=!live || s.market!=="US";
  const m = isMacro ? macroItem(current) : null;
  const points = isMacro ? m.points : bars(s);
  const periods = m?.monthly ? [12,36,60] : [20,60,120];
  const labels = m?.monthly ? ["1 年","3 年","5 年"] : ["20 日","60 日","120 日"];
  const slots = isMacro && !m.monthly ? 2 : 3;
  if (range >= slots) range = slots-1;
  const old = isMacro ? m.old : s.failed || failed.has("stocks") || (s.price && stale(s.time));
  const chart = $("focus");
  $("identity").innerHTML = isMacro ? `<h1>${esc(m.name)}</h1><span>${m.frequency}频</span>` :
    `<h1>${esc(current || "自选行情")}</h1><b>${esc(s.name)}</b><span>${marketName[s.market] || ""}</span>`;
  const delta = s.prev_close && s.price ? s.price - s.prev_close : null;
  $("quote").innerHTML = `<strong>${isMacro ? m.formatted : fmt(s.price,digits(s))}</strong>
    <small>${esc(isMacro ? (m.unit==="%" ? "" : m.unit) : s.currency)}</small>
    <b class="${isMacro ? m.color : tone(s.change_pct)}">${isMacro ? m.change : s.price ? `${signed(delta,"",digits(s))} &nbsp; ${signed(s.change_pct)}` : ""}</b>
    ${old ? '<em>数据待更新</em>' : ''}`;
  $("controls").innerHTML = `<div>${labels.slice(0,slots).map((label,i)=>`<button data-range="${i}" class="${active(i===range)}">${label}</button>`).join("")}</div>
    ${isMacro ? "" : `<div><button aria-label="折线图" title="折线图" class="${active(!candles)}" data-type="line">${icon("line")}</button>
      <button aria-label="日 K 线" title="日 K 线" class="${active(candles)}" data-type="candles">${icon("candles")}</button></div>`}
    <button id="expand" aria-label="${chart.classList.contains("expanded")?"缩小":"放大"}图表">${icon(chart.classList.contains("expanded")?"collapse":"expand")}</button>`;
  const day = s.market==="US" && s.time ? ` · 美东 ${s.time.slice(5,10)}` : "";
  const reference=m?.points.at(-2)?.[0].slice(0,m.monthly ? 7 : 10);
  $("meta").innerHTML = isMacro
    ? `<span>${external(m.url,m.source || "暂无数据")} · ${m.date || "—"}</span><span>${m.monthly ? "所属月份 · 缺报跳过" : m.unit==="bp" ? "日度利差" : "交易日 · 含盘中值"}${reference ? ` · 对比 ${reference}` : ""}</span>`
    : `<span>腾讯财经 · 北京 ${cnTime(s.time)}${day}${s.barsFailed || (points.length && s.time?.slice(0,10)!==points.at(-1)[0]) ? " · 日线待更新" : ""}</span>
      <span>${s.price ? `开 ${fmt(s.open,digits(s))}　高 ${fmt(s.high,digits(s))}　低 ${fmt(s.low,digits(s))}` : ""}</span>`;
  const limit = periods[range];
  let windowPoints = points.slice(-limit);
  if (m?.monthly && points.length) {
    const start = new Date(points.at(-1)[0]);
    start.setUTCMonth(start.getUTCMonth()+1-limit);
    windowPoints=windowPoints.filter(p=>p[0]>=start.toISOString().slice(0,10));
  }
  const averages=isMacro ? [] : movingAverage(points,20).slice(-limit);
  $("chart-key").hidden=isMacro || !windowPoints.length;
  if (!isMacro) {
    const signals=dailySignals(s,failed.has("stocks"));
    $("chart-key").innerHTML=`<span>MA20 <b>${fmt(averages.at(-1),digits(s))}</b></span>
      <span>5 日 <b class="${tone(signals.ret5)}">${signed(signals.ret5)}</b></span>
      <span>20 日 <b class="${tone(signals.ret20)}">${signed(signals.ret20)}</b></span>
      <span>量比 20 <b>${volumeLabel(signals)}</b>${signals.intraday?" 盘中":""}</span>`;
  }
  draw(windowPoints, isMacro ? m.digits : digits(s), !isMacro && candles, m?.monthly, averages);
}

// SVG 用实测容器尺寸排版，价格轴和十字光标共享同一坐标系。
function draw(data, precision, useCandles, monthly, averages) {
  const target = $("plot"), w = target.clientWidth, h = target.clientHeight;
  if (!w || !data.length) {
    target.innerHTML = `<p class="empty">${!window.marketData ? "请先启动本地看板" : busy ? "正在获取数据…" : "暂无走势数据"}</p>`;
    target.onpointermove = target.onkeydown = null;
    target.setAttribute("aria-label","暂无走势数据");
    return;
  }
  const end = data.length-1, width=w-65, bottom=h-30, top=13;
  const values = useCandles ? data.flatMap(p=>[p[3],p[4]]) : data.map(p=>p[1]);
  const ma=averages.filter(Number.isFinite);
  const min = Math.min(...values,...ma), max=Math.max(...values,...ma);
  const volumeMax=Math.max(0,...data.map(p=>p[5]||0));
  const volumeHeight=volumeMax ? Math.min(46,h*.17) : 0;
  const pad = (max-min)*0.09 || Math.max(1,Math.abs(max)*.02);
  const lo=min-pad, hi=max+pad;
  const x = i=>6+(width-12)*(end ? i/end : .5);
  const y = price=>top+(bottom-top-volumeHeight)*(hi-price)/(hi-lo);
  const day = p=>monthly ? p[0].slice(0,7) : p[0].slice(5).replace("-","/");
  const line = (x1,y1,x2,y2,style="")=>`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" ${style}/>`;
  const dotY=y(last(data));
  let svg = `<defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
    <stop stop-color="var(--blue)" stop-opacity=".32"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".01"/>
    </linearGradient></defs><g class="grid">`;
  for (let i=0;i<=4;i++) {
    const value=hi-(hi-lo)*i/4, yy=y(value);
    svg+=line(0,yy,width,yy);
    if (Math.abs(dotY-yy)>17) svg+=`<text x="${w-1}" y="${yy+4}" text-anchor="end">${fmt(value,precision)}</text>`;
  }
  const ticks = Math.min(end,Math.max(2,Math.floor(width/91)));
  for (let i=0;i<=ticks;i++) {
    const j=Math.round(i*end/(ticks||1)), xx=x(j);
    if (i && i!==ticks) svg+=line(xx,top,xx,bottom);
    svg+=`<text x="${xx}" y="${h-7}" text-anchor="${i===0?"start":i===ticks?"end":"middle"}">${esc(day(data[j]))}</text>`;
  }
  svg+="</g>";
  if (useCandles) {
    const barWidth=Math.max(1.5,Math.min(15,width/data.length*.65));
    data.forEach(([,close,open,high,low],i)=>{
      svg+=`<g class="${tone(close-open)}">${line(x(i),y(low),x(i),y(high),'stroke="currentColor"')}
        <rect x="${x(i)-barWidth/2}" width="${barWidth}" y="${Math.min(y(close),y(open))}" height="${Math.max(1,Math.abs(y(close)-y(open)))}" fill="currentColor"/></g>`;
    });
  } else {
    const path=data.map((p,i)=>`${i?"L":"M"}${x(i)},${y(p[1])}`).join("");
    svg+=`<path d="${path}L${x(end)},${bottom-volumeHeight} L${x(0)},${bottom-volumeHeight}Z" fill="url(#area)"/>
      <path d="${path}" fill="none" stroke="var(--blue)" stroke-linejoin="round" stroke-width="2.25"/>
      <circle cx="${x(end)}" cy="${dotY}" r="8" fill="#539bff44"/><circle cx="${x(end)}" cy="${dotY}" r="3.5" fill="#91c4ff"/>`;
  }
  if (ma.length>1) {
    const coords=ma.map((v,i)=>`${x(i+data.length-ma.length)},${y(v)}`).join(" ");
    svg+=`<polyline points="${coords}" stroke="var(--amber)" stroke-width="1.5" fill="none"/>`;
  }
  if (volumeMax) {
    const size=Math.min(18,(width-12)/data.length*.7);
    data.forEach(([,close,open,,,v],i)=>{
      const height=(v||0)/volumeMax*volumeHeight;
      svg+=`<rect class="${tone(close-open)}" fill="currentColor" opacity=".55" x="${x(i)-size/2}" y="${bottom-height}" width="${size}" height="${height}"/>`;
    });
  }
  svg+=line(0,dotY,width,dotY,'stroke="var(--blue)" stroke-opacity=".65" stroke-dasharray="4 4"')+
    `<rect x="${width}" y="${dotY-10}" width="65" height="20" rx="3" fill="var(--blue)"/>
    <text x="${width+32.5}" y="${dotY+4}" text-anchor="middle" fill="#07131c">${fmt(last(data),precision)}</text>`;
  target.setAttribute("aria-label",`${current} 走势 ${data[0][0]} 至 ${data[end][0]}，可用左右键查看`);
  target.innerHTML = `<svg width="${w}" height="${h}">${svg}</svg><div id="cross" hidden></div><div id="tip" hidden></div>`;
  let index=end;
  function inspect(i) {
    index = Math.max(0,Math.min(i,end));
    const [date,price,o,high,low]=data[index];
    $("cross").hidden=$("tip").hidden=false;
    $("cross").style.left=x(index)+"px";
    $("tip").innerHTML=`${esc(monthly?date.slice(0,7):date)}<strong>${fmt(price,precision)}</strong>`+
      (o ? `开 ${fmt(o,precision)}<br>高 ${fmt(high,precision)}<br>低 ${fmt(low,precision)}<br>MA20 ${fmt(averages[index],precision)}` : "");
    $("tip").style.left = (x(index)>w/2 ? x(index)-$("tip").offsetWidth-14 : x(index)+14)+"px";
  }
  target.onpointermove=e=>inspect(Math.round((e.clientX-target.getBoundingClientRect().left-6)*end/(width-12)));
  target.onkeydown=e=>{if (["ArrowRight","ArrowLeft"].includes(e.key)) inspect(index+(e.key==="ArrowRight"?1:-1));};
  target.onpointerleave=target.onblur=()=>{ if ($("tip")) $("tip").hidden=$("cross").hidden=true; };
}

function related(text) {
  return matchSymbols(stocks,text);
}
let rssArticles=[];
function tickerStories() {
  const items=new Map();
  for (const item of [...(news.data||[]),...rssArticles]) {
    if (related(item.title+" "+item.detail).includes(current)) items.set(item.url,item);
  }
  const stories=[...items.values()].sort((a,b)=>(Date.parse(b.time)||0)-(Date.parse(a.time)||0));
  $("stories-title").textContent=`${current} · 相关资讯 (${stories.length})`;
  $("stories-list").innerHTML=stories.map(item=>{
    if (!/^https?:\/\//i.test(item.url)) return "";
    return `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">
      <small>${esc(item.source)} · ${cnTime(item.time)} ↗</small>
      <strong>${esc(item.title)}</strong>${item.detail?`<p>${esc(item.detail)}</p>`:""}</a>`;
  }).join("") || '<p class="empty">最近的快讯和订阅中未找到相关内容</p>';
  $("stories").showModal();
}
$("ticker-stories").onclick=tickerStories;
function renderNews() {
  const keyword=$("keyword").value.trim().toLowerCase(), source=$("source").value;
  const root=$("feed"), offset=root.scrollTop;
  const visible=(news.data||[]).filter(n=>
    (category==="全部" || n.category===category || (category==="自选" && related(n.title+" "+n.detail).length)) && (!source || source===n.source)
    && (!$("kind").value || eventKind(n)===$("kind").value)
    && (!$("important").checked || n.important) && `${n.title} ${n.detail}`.toLowerCase().includes(keyword));
  $("wire-count").textContent=`${visible.length} 条快讯`;
  const expanded = all("#feed details[open]").map(el=>el.dataset.key);
  const first = all("#feed article").find(el=>el.offsetTop>=offset);
  const oldY=first?.offsetTop;
  $("categories").innerHTML=["全部","自选","宏观","市场","公司","加密"].map(c=>
    `<button class="${active(c===category)}" data-category="${c}">${c}</button>`).join("");
  let day="";
  root.innerHTML=visible.map(n=>{
    const date=cnTime(n.time,true).slice(0,10);
    const marker = day!==date && date!==cnTime(Date.now(),true).slice(0,10) ? `<div class="date">${date}</div>` : "";
    day=date;
    const title=esc(n.title), matches=related(n.title+" "+n.detail), kind=eventKind(n);
    return `${marker}<article class="${n.important?"hot":""}" data-key="${esc(n.url)}">
      <div class="byline"><time title="${date} 北京时间">${short(n.time)}</time><span>${kind==="其他"?esc(n.category):kind}</span>
      ${n.important?"<b>重要</b>":""}${matches.length?`<b class="match">${esc(matches[0])}</b>`:""}${external(n.url,n.source)}</div>
      ${n.detail?`<details data-key="${esc(n.url)}" ${expanded.includes(n.url)?"open":""}><summary>${title}</summary><p>${esc(n.detail)}</p></details>` : `<div class="headline">${title}</div>`}
    </article>`;
  }).join("") || `<p class="empty">${news.data ? (category==="自选"?"近期快讯没有匹配到自选代码或名称":"没有符合筛选条件的快讯") : busy ? "正在获取快讯…" : "暂无快讯，请稍后刷新"}</p>`;
  const anchor=first && all("#feed article").find(el=>el.dataset.key===first.dataset.key);
  if (anchor && offset>10) root.scrollTop=offset+anchor.offsetTop-oldY;
}
function filterNews() { $("feed").scrollTop=0; renderNews(); }

function selectItem(id) {
  current=id;
  renderMacro();
  renderFocus();
  renderTable();
}
function navigate() {
  const hash=location.hash.slice(1);
  view=["watch","macro","wire","reader","agenda","radar"].includes(hash) ? hash : "overview";
  document.body.dataset.view=view;
  all("nav a").forEach(a=>{
    const here=a.hash==="#"+view;
    a.classList.toggle("active",here);
    if (here) {
      a.setAttribute("aria-current","page");
      a.scrollIntoView({block:"nearest",inline:"nearest"});
    } else a.removeAttribute("aria-current");
  });
  if (view!=="wire" && $("kind").value) { $("kind").value=""; filterNews(); }
  if (view!=="watch") {
    $("screen").value="";
    if (["ret5","ret20","distance"].includes(sort)) sort="";
  }
  if (view==="macro" && !specs[current]) current=macroIds[0];
  if (view==="watch" && !watch.includes(current)) current=watch[0];
  selectItem(current);
  window.scrollTo(0,0);
}

function status() {
  const issues=[];
  if (failed.has("stocks") || stocks.some(s=>s.failed)) issues.push("行情");
  if (failed.has("macro") || Object.values(series).some(s=>s.failed)) issues.push("宏观");
  if (news.failed || failed.has("news")) issues.push("快讯");
  const missing = news.data && ["方程式新闻","华尔街见闻"].find(source=>!news.data.some(n=>n.source===source));
  $("source-info").textContent= `快讯采集 ${cnTime(news.at)}。${missing ? `本次无${missing}数据。` : ""}雅虎数据缓存 5 分钟，FRED 缓存 1 小时，月度缓存 6 小时。快讯分类与重要性由规则筛选。`;
  const note=$("notice");
  note.hidden=live && !issues.length;
  note.textContent=live ? `${issues.join("、")}部分数据未更新，已保留可用数据，请核对日期。`
    : `${boot.at ? `离线快照 · ${cnTime(boot.at,true)} 北京时间。` : ""}运行 python3 -m pulse --open 可启动自动刷新、自选管理和 RSS 订阅。`;
  const at=[news.at,...stocks.map(s=>s.at)].filter(Boolean).sort().at(-1);
  const cadence=Number($("cadence").value);
  $("status").textContent=(live ? busy ? "正在刷新" : cadence ? `每 ${cadence} 秒刷新` : "手动刷新" : "离线快照")+
    (at ? `　最近采集 ${short(at)}` : "");
  $("refresh").disabled=busy;
}
async function request(path) {
  const response=await fetch("/api/"+path,{signal:AbortSignal.timeout(20000)});
  if (!response.ok) throw Error("接口暂不可用");
  return response.json();
}
async function update(key) {
  const names=watch.join(",");
  try {
    const result=await request(key+(key==="stocks"?"?symbols="+encodeURIComponent(names):""));
    failed.delete(key);
    if (key==="stocks") {
      if (names!==watch.join(",")) return;
      stocks=result.map(s=>s.price ? s : {...stocks.find(old=>old.symbol===s.symbol),...s});
    } else if (key==="news") {
      news={...news,...result};
      captureEvents(result.data,"news");
    } else {
      for (const [key,value] of Object.entries(result)) series[key]={...series[key],...value};
    }
  } catch {
    failed.add(key);
  }
  if (key==="news") renderNews();
  if (key==="macro") renderMacro();
  if (key==="stocks") {
    renderTable();
    renderNews();
    document.dispatchEvent(new Event("quotes-updated"));
  }
  if (key===(specs[current]?"macro":"stocks")) renderFocus();
}
async function refresh() {
  if (!live || busy) return;
  busy=true;
  status();
  refreshSectors();
  try {
    await Promise.all(["macro","news",...(watch.length?["stocks"]:[])].map(update));
  } finally {
    busy=false;
    status();
    if (!news.data) renderNews();
    if (failed.has("stocks")) renderTable();
    renderFocus();
  }
}
function schedule() {
  clearInterval(timer);
  const seconds=Number($("cadence").value);
  if (seconds && live) timer=setInterval(()=>{ if (!document.hidden) refresh(); },seconds*1000);
  status();
}
function openPicker() {
  $("feedback").textContent="";
  $("ticker").value="";
  const list=[...new Set([...boot.defaults,"NVDA","SPY","TSLA","09988.HK","000001.SZ"])];
  $("suggest").innerHTML=list.filter(id=>!watch.includes(id)).map(id=>`<button data-suggest="${esc(id)}">${esc(id)}</button>`).join("");
  $("picker").showModal();
  $("ticker").focus();
}
$("new-stock").onsubmit=async event=>{
  event.preventDefault();
  const raw=$("ticker").value.trim();
  if (!raw || raw.includes(",")) return $("feedback").textContent="每次请输入一个代码";
  if (watch.length>=boot.limit) return $("feedback").textContent=`最多关注 ${boot.limit} 只股票`;
  const submit=event.target.querySelector("button");
  if (submit.disabled) return;
  submit.disabled=true;
  $("feedback").textContent="正在核对行情…";
  try {
    const [item]=await request("stocks?symbols="+encodeURIComponent(raw));
    if (!$("picker").open || raw!==$("ticker").value.trim()) return;
    if (!item?.price || item.failed) return $("feedback").textContent="未获取到报价，请检查代码或稍后重试";
    if (watch.includes(item.symbol)) return $("feedback").textContent="这只股票已在自选中";
    stocks.push(item);
    watch.push(item.symbol);
    save("watch",watch);
    document.dispatchEvent(new Event("watch-changed"));
    renderNews();
    $("market").value="";
    $("picker").close();
    selectItem(item.symbol);
    toast(`已添加 ${item.symbol}`);
  } catch {
    $("feedback").textContent="请检查代码格式、网络和本地服务";
  } finally { submit.disabled=false; }
};
function removeItem(id) {
  const index=watch.indexOf(id);
  const item=stocks.find(s=>s.symbol===id);
  watch.splice(index,1);
  stocks=stocks.filter(s=>s.symbol!==id);
  save("watch",watch);
  document.dispatchEvent(new Event("watch-changed"));
  renderNews();
  selectItem(current===id ? watch[0] : current);
  toast(`已移除 ${id}`,()=>{
    if (watch.includes(id) || watch.length>=boot.limit) return;
    watch.splice(index,0,id);
    if (item) stocks.push(item);
    save("watch",watch);
    document.dispatchEvent(new Event("watch-changed"));
    renderNews();
    selectItem(id);
    refresh();
  });
}
function expand() {
  const expanded=$("focus").classList.toggle("expanded");
  document.body.classList.toggle("locked",expanded);
  renderFocus();
  $("expand").focus();
}
document.addEventListener("click",event=>{
  const button=event.target.closest("button,[data-focus]");
  if (!button) return;
  const data=button.dataset;
  if ("close" in data) button.closest("dialog").close();
  if (data.remove) removeItem(data.remove);
  if (data.suggest) { $("ticker").value=data.suggest; $("ticker").focus(); }
  if (data.focus) {
    selectItem(data.focus);
    if ($("focus").getBoundingClientRect().top<0) $("focus").scrollIntoView({block:"start"});
  }
  if (data.sort) {
    direction=sort===data.sort ? -direction : -1;
    sort=data.sort;
    renderTable();
  }
  if (data.category) { category=data.category; filterNews(); }
  if (data.range) { range=Number(data.range); renderFocus(); }
  if (data.type) { candles=data.type==="candles"; renderFocus(); }
  if (button.id==="expand") expand();
});
document.addEventListener("keydown",event=>{
  if (event.key==="Escape" && !document.querySelector("dialog[open]") && $("focus").classList.contains("expanded")) expand();
});
$("add").onclick=openPicker;
$("screen").onchange=$("market").onchange=renderTable;
$("kind").onchange=filterNews;
$("important").onchange=$("source").onchange=$("keyword").oninput=filterNews;
$("filter").onclick=()=>{
  const open=$("search").hidden;
  $("search").hidden=!open;
  $("filter").setAttribute("aria-expanded",String(open));
  if (open) $("keyword").focus();
  else { $("keyword").value=$("source").value=""; filterNews(); }
};
$("settings").onclick=()=>$("preferences").showModal();
$("refresh").onclick=refresh;
$("refresh").hidden=$("add").hidden=!live;
$("cadence").disabled=!live;
$("cadence").value=live ? read("cadence","30") : "0";
$("cadence").onchange=()=>{ save("cadence",$("cadence").value); schedule(); };
$("palette").value=read("palette","cn");
document.body.dataset.palette=$("palette").value;
$("palette").onchange=()=>{ document.body.dataset.palette=$("palette").value; save("palette",$("palette").value); };
function clock() { $("clock").innerHTML=`北京 <strong>${short(Date.now())}</strong>`; }
clock();
setInterval(clock,1000);
window.addEventListener("hashchange",navigate);
document.addEventListener("visibilitychange",()=>{
  if (!document.hidden && Number($("cadence").value)) refresh();
});
new ResizeObserver(renderFocus).observe($("plot"));
schedule();
refresh();
navigate();
renderNews();
