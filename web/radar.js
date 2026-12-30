"use strict";

function compareValues(a,b,direction=-1) {
  if (!Number.isFinite(a)) return Number.isFinite(b)?1:0;
  return Number.isFinite(b) ? direction*(a-b) : -1;
}
function movingAverage(data,n) {
  let sum=0;
  return data.map((point,i)=>{
    sum+=point[1];
    if (i>=n) sum-=data[i-n][1];
    return i+1<n ? null : sum/n;
  });
}
function dailySignals(item,unavailable,now=Date.now()) {
  const m=item.metrics, at=Date.parse(item.time);
  if (unavailable || item.barsFailed || item.failed || !Number.isFinite(at) ||
      now-at>4*86400000 || at-now>300000 || !m?.date || m.date!==item.time.slice(0,10)) return {};
  return {ret5:m.ret5,ret20:m.ret20,rvol20:m.rvol20,intraday:m.intraday,
    distance:m.ma50>0 && m.close>0 ? (m.close/m.ma50-1)*100 : null};
}
function screenMatch(item,key) {
  switch(key) {
    case "volume": return item.rvol20>=1.5;
    case "above": return item.distance>0;
    case "below": return item.distance<0;
    case "strength": return item.ret5>0 && item.ret20>0;
    default: return true;
  }
}
function volumeLabel(s) {
  return Number.isFinite(s.rvol20) ? fmt(s.rvol20)+"×"+(s.intraday ? "⋆" : "") : "—";
}
function sectorBreadth(rows,n) {
  const ret="ret"+n, rel="rel"+n;
  const ready=rows.filter(item=>!item.failed && Number.isFinite(item[rel]));
  const ma=ready.filter(item=>item.ma50>0 && item.close>0);
  return {
    covered:ready.length,
    up:ready.filter(item=>item[ret]>0).length,
    down:ready.filter(item=>item[ret]<0).length,
    stronger:ready.filter(item=>item[rel]>0).length,
    above:ma.filter(item=>item.close>item.ma50).length, maCount:ma.length,
  };
}
let sectorResult, sectorBusy=false, sectorPeriod=1;
async function refreshSectors() {
  if (!live || sectorBusy) return;
  sectorBusy=true;
  if (!sectorResult) renderSectors();
  try {
    const data=await request("sectors");
    sectorResult=data.data ? data : {...sectorResult,failed:true};
  } catch {
    sectorResult={...sectorResult,failed:true};
  } finally {
    sectorBusy=false;
    renderSectors();
  }
}
function renderSectors() {
  const data=sectorResult?.data, strip=$("sector-strip");
  const loading=sectorBusy?"正在更新板块…":live?"行业数据暂不可用，稍后刷新":"此快照未包含行业数据";
  const n=sectorPeriod;
  all("[data-period]").forEach(button=>button.setAttribute("aria-pressed",String(+button.dataset.period===n)));
  const rows=data?.rows || [];
  const ret="ret"+n, rel="rel"+n;
  const byRank=days=>[...rows].sort((a,b)=>compareValues(a["rel"+days],b["rel"+days]));
  const daily=sectorBreadth(rows,1);
  const staleData=sectorResult?.failed || (data?.asOf && stale(data.asOf,5));
  const label=staleData ? " · 待更新" : "";
  const micro=byRank(1).map(row=>{
    const change=Number.isFinite(row.rel1)?row.ret1:null;
    const intensity=Number.isFinite(change) ? Math.min(35,9+Math.abs(change)*9) : 0;
    return `<div class="${tone(change)}" style="--heat:${intensity}%" title="${esc(row.name)} · ${esc(row.symbol)}">
      <span>${esc(row.name)}</span><b>${signed(change)}</b></div>`;
  }).join("");
  strip.innerHTML=`<div class="strip-head"><h2>${icon("sectors")}美股行业 ETF</h2>
    <small>${daily.covered?`${esc(data.asOf.slice(5))} 收盘${label}　<span class="up">${daily.up} 涨</span>　<span class="down">${daily.down} 跌</span>${daily.covered!==11?`　覆盖 ${daily.covered}/11`:""}`:loading}</small>
    <span>板块雷达 →</span></div>${daily.covered?`<div class="heat">${micro}</div>`:""}`;
  $("radar-date").textContent=data?.asOf?`${data.asOf} 美东收盘${label}　·　${data.source}　·　行业 SPDR ETF 对比 SPY`:loading;
  $("sector-note").textContent=data?.note||"";
  if (!data?.asOf || data.benchmark.failed) {
    $("breadth").hidden=true;
    $("sector-table").innerHTML=`<p class="empty">${loading}</p>`;
    return;
  }
  const b=sectorBreadth(rows,n), benchmark=data.benchmark;
  const tally=(caption,count,total)=>`<div><small>${caption}</small><strong>${total?count:"—"}<small> / ${total}</small></strong>
    <i style="--portion:${total?100*count/total:0}%"></i></div>`;
  $("breadth").hidden=false;
  $("breadth").innerHTML=`<div><small>SPY · ${n} 日涨跌</small><strong class="${tone(benchmark[ret])}">${signed(benchmark[ret])}</strong>
    <span class="${tone(benchmark.ret20)}">${spark(benchmark.closes.map(v=>[0,v]),20)}</span></div>
    ${tally(`${n} 日上涨行业`,b.up,b.covered)}${tally(`${n} 日强于 SPY`,b.stronger,b.covered)}${tally("收盘高于 MA50",b.above,b.maCount)}`;
  const extent=Math.max(.01,...rows.map(row=>Math.abs(row[rel]||0)));
  $("sector-table").innerHTML=`<div class="sector-row captions"><span>行业 / 代码</span><span>近 20 日</span>
    <span>${n} 日涨跌</span><span>相对 SPY · 百分点</span><span>收盘 / MA50</span><span>量比 20</span></div>`+
    byRank(n).map(row=>{
      const valid=Number.isFinite(row[rel]), change=valid?row[ret]:null;
      const width=Math.abs(row[rel]||0)/extent*50;
      return `<div class="sector-row">
        <div><small>${row["rank"+n]||"–"}</small><strong>${esc(row.name)}</strong> <small>${esc(row.symbol)}</small></div>
        <div class="${tone(row.ret20)}">${row.failed?"—":spark(row.closes.map(v=>[0,v]))}</div>
        <div class="${tone(change)}">${signed(change)}</div>
        <div class="deviation ${tone(row[rel])}"><div><i style="width:${width}%"></i></div>${signed(row[rel],"")}</div>
        <div>${row.failed?"—":`${fmt(row.close)} <small>/ ${fmt(row.ma50)}</small>`}</div>
        <div class="${row.rvol20>=1.5?"surge":""}">${row.failed?"—":volumeLabel(row)}</div>
      </div>`;
    }).join("");
}
if (typeof module!=="undefined") module.exports={movingAverage,dailySignals,screenMatch,compareValues,sectorBreadth};
else document.addEventListener("DOMContentLoaded",()=>{
  if (!live) sectorResult=boot.sectors;
  all("[data-period]").forEach(button=>button.onclick=()=>{
    sectorPeriod=+button.dataset.period;
    renderSectors();
  });
  renderSectors();
});
