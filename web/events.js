"use strict";

function eventKind(item) {
  const text=`${item.title} ${item.detail||""}`;
  if (/业绩指引|上调.{0,8}预期|下调.{0,8}预期|指引|guidance|outlook for (?:fiscal|20\d\d)/i.test(text)) return "指引";
  if (/股份回购|股票回购|回购股份|回购股票|股回购|回購|share repurchase|buyback/i.test(text) ||
      (item.category==="公司" && text.includes("回购"))) return "回购";
  if (/并购|併購|收购|收購|要约|acquisition|merger|takeover/i.test(text)) return "并购";
  if (/财报|季报|年报|中报|业绩|財報|業績|earnings|quarterly results/i.test(text)) return "财报";
  if (/立案|监管|反垄断|行政处罚|执法|enforcement action|antitrust/i.test(text)) return "监管";
  if (item.category==="宏观" || /央行|美联储|非农|通胀|降息|加息|\b(FOMC|inflation|GDP|CPI|payrolls)\b/i.test(text)) return "宏观";
  return "其他";
}

function estimateSnapshot(event) {
  const estimate=event?.estimate;
  if (!event?.symbol || !event.date || !Number.isFinite(estimate?.eps)) return null;
  const {eps,analysts,previous,provider}=estimate;
  const parts=[`EPS 一致预期 $${eps.toFixed(2)}`];
  if (Number.isInteger(analysts)) parts.push(`${analysts} 位分析师`);
  if (Number.isFinite(previous)) parts.push(`上年同期 $${previous.toFixed(2)}`);
  return {title:`${event.symbol} · ${event.date} 预计财报`,source:"Nasdaq / Zacks",
    url:`${event.url}#estimate-${event.date}`,category:"财报",detail:parts.join(" · "),
    symbols:[event.symbol],estimate:{eps,analysts,previous,provider,date:event.date}};
}
function collectVersions(history,items,channel,capturedAt) {
  // Only explicitly selected public article fields, never the subscription URL or reader state.
  const key=item=>JSON.stringify([item.source,item.url]);
  const latest=new Map();
  for (const item of history) if (!latest.has(key(item))) latest.set(key(item),item);
  const additions=[];
  for (const record of items) {
    if (!record.title || !record.source || !/^https?:\/\//i.test(record.url)) continue;
    const item={source:record.source,url:record.url,title:record.title,detail:record.detail||"",
      time:record.time||null,captured_at:capturedAt,kind:eventKind(record),
      category:record.category||"RSS",important:!!record.important,channel};
    if (channel==="estimate") Object.assign(item,{kind:"盈利预期",estimate:record.estimate,symbols:record.symbols});
    const id=key(item), prior=latest.get(id);
    if (prior && prior.title===item.title && prior.detail===item.detail && prior.time===item.time &&
        JSON.stringify(prior.estimate)===JSON.stringify(item.estimate)) continue;
    latest.set(id,item);
    additions.push(item);
  }
  return additions.length?[...additions,...history].slice(0,500):history;
}
let eventVersions=[], keepVersions=false;
function persistVersions() {
  try {
    if (keepVersions) localStorage.setItem("pulse.events",JSON.stringify(eventVersions));
    else localStorage.removeItem("pulse.events");
  } catch {
    toast("无法更新浏览器存档，请检查站点存储空间或权限");
  }
}
function captureEvents(items,channel) {
  if (!items?.length || !live) return;
  const next=collectVersions(eventVersions,items,channel,new Date().toISOString());
  if (next===eventVersions) return;
  eventVersions=next;
  if (keepVersions) persistVersions();
  if ($("event-vault").open) vaultStats();
}
function exportableEvents() {
  const channel=$("export-channel").value;
  const term=$("event-search").value.trim().toLowerCase();
  return eventVersions.filter(item=>(!channel || item.channel===channel) &&
    `${item.source} ${item.kind} ${item.title} ${item.detail}`.toLowerCase().includes(term));
}
function vaultStats() {
  const selected=exportableEvents();
  $("vault-count").textContent=`已记录 ${eventVersions.length} 条，当前选中 ${selected.length} 条。`+
    (selected.length?`最早收到 ${cnTime(selected.at(-1).captured_at,true)}（北京）。`:"");
  $("event-export").disabled=!selected.length;
  $("clear-events").disabled=!eventVersions.length;
  $("vault-list").innerHTML=selected.map(item=>{
    const source=esc(item.source);
    const url=/^https?:\/\//i.test(item.url)?`<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${source} ↗</a>`:source;
    return `<div><small>${esc(item.kind)} · 收到 ${cnTime(item.captured_at)}${item.time?" · 发布 "+cnTime(item.time):""}　${url}</small>
      <details><summary>${esc(item.title)}</summary><p>${esc(item.detail)||"来源未提供摘要"}</p></details></div>`;
  }).join("")||`<p class="empty">暂无匹配的存档</p>`;
}
function epsDifference({actual,consensus}) {
  return Number.isFinite(actual) && Number.isFinite(consensus) ? actual-consensus : null;
}
async function showEarnings() {
  const symbol=current, modal=$("surprises"), target=$("eps-rows");
  $("eps-title").textContent=`${symbol} · 最近四季 EPS`;
  target.textContent="正在读取 Nasdaq 财报…";
  modal.showModal();
  const result=await request("surprises?symbol="+encodeURIComponent(symbol)).catch(()=>null);
  if (!modal.open || current!==symbol) return;
  const rows=result?.data?.rows;
  if (!rows?.length || result.data.symbol!==symbol) {
    target.textContent=result?.data?"该标的暂无可查看的季度数据":"Nasdaq 暂不可用，请稍后再试";
    return;
  }
  target.innerHTML=`<div class="eps-row captions"><span>财季 / 报告日期</span><span>实际</span><span>预期</span><span>差额</span></div>`+
    rows.map(row=>{
      const diff=epsDifference(row);
      return `<div class="eps-row"><span>${esc(row.quarter)}<small>${esc(row.date)}</small></span>
        <span>${fmt(row.actual)}</span><span>${fmt(row.consensus)}</span><b class="${tone(diff)}">${signed(diff,"")}</b></div>`;
    }).join("")+`<p><a href="https://www.nasdaq.com/market-activity/stocks/${encodeURIComponent(symbol.toLowerCase())}/earnings" target="_blank" rel="noopener noreferrer">Nasdaq ↗</a>
      · 采集 ${cnTime(result.at,true)} ${result.failed?" · 更新失败，保留上次值":""}</p>`;
}
if (typeof module!=="undefined") module.exports={eventKind,collectVersions,estimateSnapshot,epsDifference};
else {
  try {
    const saved=JSON.parse(localStorage.getItem("pulse.events"));
    if (Array.isArray(saved)) { eventVersions=saved.slice(0,500); keepVersions=true; }
  } catch { /* 页面内暂存仍可用 */ }
  document.addEventListener("DOMContentLoaded",()=>{
    $("event-open").hidden=$("archive-link").hidden=!live;
    if (!live) return;
    $("ticker-earnings").onclick=showEarnings;
    $("keep-events").checked=keepVersions;
    $("event-open").onclick=$("archive-link").onclick=()=>{
      vaultStats();
      $("event-vault").showModal();
    };
    $("keep-events").onchange=()=>{
      if (!$("keep-events").checked && !confirm("关闭保留会移除已保存的浏览器副本，当前页面内容仍可导出。继续吗？")) {
        $("keep-events").checked=true;
        return;
      }
      keepVersions=$("keep-events").checked;
      persistVersions();
    };
    $("event-search").oninput=$("export-channel").onchange=vaultStats;
    $("clear-events").onclick=()=>{
      if (!confirm("清空当前存档？新采集的内容仍会继续记录。")) return;
      eventVersions=[];
      persistVersions();
      vaultStats();
    };
    $("event-export").onclick=()=>{
      const events=exportableEvents().map(item=>({...item,symbols:item.symbols??related(`${item.title} ${item.detail}`)}));
      const now=new Date().toISOString();
      const payload=JSON.stringify({version:1,exported_at:now,events});
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob([payload],{type:"application/json"}));
      link.download=`pulse-events-${now.slice(0,19).replaceAll(":","")}.json`;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1000);
    };
  });
}
