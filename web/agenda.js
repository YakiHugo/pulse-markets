"use strict";

// Timed releases use Beijing time. An estimate without a clock keeps its US date.
function agendaDay(event) {
  return event.time ? new Date(Date.parse(event.time)+8*3600000).toISOString().slice(0,10) : event.date;
}

function upcomingEvents(events, days, now=Date.now()) {
  const eastern=new Intl.DateTimeFormat("sv-SE",{timeZone:"America/New_York"}).format(now);
  const end=agendaDay({time:new Date(now+days*86400000).toISOString()});
  const key=event=>agendaDay(event)+(event.time?new Date(Date.parse(event.time)+28800000).toISOString().slice(11,16):"99:99");
  return events.filter(e=>(e.time?Date.parse(e.time)>now:e.date>=eastern) && agendaDay(e)<end)
    .sort((a,b)=>key(a).localeCompare(key(b)));
}

function calendarFile(events) {
  const utc=value=>new Date(value).toISOString().replace(/[-:]/g,"").replace(/\.\d{3}Z$/,"Z");
  const clean=s=>s.replace(/\\/g,"\\\\").replace(/\r\n?|\n/g,"\\n").replace(/[,;]/g,"\\$&");
  const lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Pulse Markets//Calendar//ZH"];
  const stamp=utc(Date.now());
  for (const e of events) {
    lines.push("BEGIN:VEVENT",`UID:${clean(e.id)}@pulse-markets.local`,`DTSTAMP:${stamp}`,
      e.time ? `DTSTART:${utc(e.time)}` : `DTSTART;VALUE=DATE:${e.date.replaceAll("-","")}`,
      `SUMMARY:${clean(e.title)}`,`DESCRIPTION:${clean(e.detail)}`,`URL:${e.url.replace(/[\r\n]/g,"")}`,"END:VEVENT");
  }
  lines.push("END:VCALENDAR");
  const encoder=new TextEncoder();
  return lines.map(line=>{
    let result="",length=0;
    for (const ch of line) {
      const size=encoder.encode(ch).length;
      if (length+size>75) { result+="\r\n "; length=1; }
      result+=ch;
      length+=size;
    }
    return result;
  }).join("\r\n")+"\r\n";
}

if (typeof module!=="undefined") module.exports={agendaDay,upcomingEvents,calendarFile};
else (() => {
  let macro=boot.agenda||{}, reports=[], category="全部", shown=[];
  let loading=false, reportError=false, requested="", last=0;
  const types=["全部","就业","通胀","利率","财报"];
  const time=e=>e.time?cnTime(e.time,true).slice(11,16):"美东日期";
  function drawAgenda() {
    const allEvents=[...(macro.data||[]),...reports.flatMap(r=>r.event?[r.event]:[])];
    const events=upcomingEvents(allEvents,Number($("horizon").value));
    const next=upcomingEvents(allEvents,365)[0];
    $("upcoming").hidden=!next;
    if (next) {
      $("upcoming").innerHTML=`${icon("calendar")}<span>下一项</span>
        <b>${agendaDay(next).slice(5)} ${time(next)}</b> ${esc(next.title)}
        ${isBackup(next)?'<em>备用日程</em>':""}<span>财经日历 →</span>`;
    }
    $("event-types").innerHTML=types.map(t=>`<button class="${active(t===category)}" data-category-name="${t}">${t}
      <small>${events.filter(e=>t==="全部"||e.category===t).length}</small></button>`).join("");
    shown=events.filter(e=>category==="全部"||e.category===category);
    $("ical").disabled=!shown.length;
    const help=["发布时间按北京时间显示。未明确时刻的事件保留美东日期。"];
    if (loading) help.push("正在更新…");
    if (macro.at) help.push(`宏观日程采集于 ${cnTime(macro.at)}。`);
    if (macro.failed) help.push("宏观日程更新失败，已有数据可能过期。");
    if (reportError) help.push("财报查询失败，请稍后重试。");
    const absent=reports.filter(r=>!r.event||r.failed).map(r=>r.symbol);
    if (absent.length) help.push(`未获取最新财报日 ${absent.join("、")}。`);
    help.push(live?"美股财报为预计日期，以公司公告为准。":"离线快照不包含财报。");
    $("agenda-info").textContent=help.join(" ");
    let month="";
    $("event-list").innerHTML=shown.map(e=>{
      const day=agendaDay(e);
      const heading=month!==day.slice(0,7)?`<h2>${day.slice(0,4)} 年 ${Number(day.slice(5,7))} 月</h2>`:"";
      month=day.slice(0,7);
      const backup=isBackup(e);
      const forecast=estimateSnapshot(e);
      const url=/^https:\/\//.test(e.url)?`<a href="${esc(e.url)}" rel="noopener noreferrer" target="_blank">${esc(e.source)} ↗</a>`:esc(e.source);
      return `${heading}<div class="event-row">
        <time>${day.slice(5)}<small>${time(e)}</small></time>
        <div><strong>${esc(e.title)}</strong><span class="tag">${esc(e.category)}</span>${backup?"<em>备用</em>":""}
        <p>${esc(e.detail.replace(/^【备用】/,""))}</p>${forecast?`<p class="forecast">${esc(forecast.detail)}<br>
          ${esc(forecast.source)} · 采集 ${cnTime(reports.find(r=>r.symbol===e.symbol)?.at)}</p>`:""}</div>${url}</div>`;
    }).join("") || `<p class="empty">${loading?"正在更新日程…":"所选时间范围内暂无匹配日程"}</p>`;
  }
  function isBackup(e) {
    return e.detail.includes("备用") || (e.symbol ? reportError||reports.find(r=>r.symbol===e.symbol)?.failed : macro.failed);
  }
  function symbols() { return watch.filter(id=>/^[A-Z]/.test(id)).join(","); }
  async function updateAgenda(force=false) {
    if (!live || loading || (!force && symbols()===requested && Date.now()-last<3600000)) return;
    loading=true;
    requested=symbols();
    drawAgenda();
    if (!requested) { reports=[]; reportError=false; }
    const results=await Promise.allSettled([
      request("calendar"),
      requested ? request("earnings?symbols="+encodeURIComponent(requested)) : [],
    ]);
    macro=results[0].status==="fulfilled"?results[0].value:{...macro,failed:true};
    reportError=results[1].status==="rejected";
    reports=reportError?reports.filter(r=>watch.includes(r.symbol)):results[1].value;
    if (!reportError) captureEvents(reports.filter(r=>!r.failed && watch.includes(r.symbol))
      .map(r=>estimateSnapshot(r.event)).filter(Boolean),"estimate");
    loading=false;
    last=Date.now();
    drawAgenda();
    if (symbols()!==requested) updateAgenda();
  }
  $("event-types").onclick=event=>{
    const id=event.target.closest("button")?.dataset.categoryName;
    if (id) { category=id; drawAgenda(); }
  };
  $("horizon").onchange=drawAgenda;
  $("upcoming").onclick=()=>{ category="全部"; $("horizon").value="365"; };
  $("ical").onclick=()=>{
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([calendarFile(shown)],{type:"text/calendar;charset=utf-8"}));
    link.download="pulse-calendar.ics";
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  window.addEventListener("hashchange",()=>{ drawAgenda(); updateAgenda(); });
  $("refresh").addEventListener("click",()=>updateAgenda(true));
  document.addEventListener("watch-changed",()=>updateAgenda());
  setInterval(()=>{
    if (document.hidden) return;
    drawAgenda();
    if (Number($("cadence").value)) updateAgenda();
  },60000);
  drawAgenda();
  updateAgenda();
})();
