"use strict";

function quoteReady(stock, now=Date.now()) {
  if (!stock || stock.failed || !stock.time || !Number.isFinite(stock.price) || stock.price<=0) return false;
  const age=now-Date.parse(stock.time);
  return age>=-60000 && age<=45*60000;
}

// A rule is one-shot. A failed fetch must never trigger from the old display value.
function alertHit(rule,stock,now=Date.now()) {
  if (!rule.enabled || !quoteReady(stock,now) || stock.symbol!==rule.symbol ||
      !Number.isFinite(rule.value) || rule.value<=0) return false;
  switch (rule.kind) {
    case "above": return stock.price>=rule.value;
    case "below": return stock.price<=rule.value;
    case "gain": return Number.isFinite(stock.change_pct) && stock.change_pct>=rule.value;
    case "loss": return Number.isFinite(stock.change_pct) && stock.change_pct<=-rule.value;
    default: return false;
  }
}

if (typeof module!=="undefined") module.exports={alertHit,quoteReady};
else (() => {
  $("alerts-open").hidden=$("ticker-alert").hidden=!live;
  if (!live) return;
  const names={above:"价格 ≥",below:"价格 ≤",gain:"日涨幅 ≥",loss:"日跌幅 ≥"};
  const percentage=kind=>kind==="gain" || kind==="loss";
  const label=r=>`${r.symbol} · ${names[r.kind]} ${r.value}${percentage(r.kind)?"%":""}`;
  let state=read("alerts",{rules:[],history:[],unread:0});
  function drawStatus() {
    const unseen=state.unread;
    $("alert-dot").hidden=$("alert-banner").hidden=!unseen;
    $("alert-banner").textContent=unseen ? `已触发 ${unseen} 条提醒　${state.history[0].text}　查看记录 →` : "";
  }
  function persist() {
    save("alerts",state);
    drawStatus();
  }
  function sample() {
    const s=stocks.find(s=>s.symbol===$("alert-stock").value);
    $("unit").textContent=percentage($("condition").value)?"%":s?.currency||"原币";
    const msg=s?.price?`最近 ${fmt(s.price,digits(s))} ${s.currency} · ${signed(s.change_pct)} · 北京 ${cnTime(s.time)}`:"暂无报价";
    $("sample").textContent=watch.length ? msg+(!quoteReady(s)||failed.has("stocks")?" · 等待新报价":"") : "请先添加自选股";
    $("new-alert").querySelector("button").disabled=!watch.length;
  }
  function render() {
    sample();
    $("rules").innerHTML=state.rules.map((r,i)=>{
      const status=!r.enabled?"已触发":!watch.includes(r.symbol)?"已移出自选":
        failed.has("stocks")||!quoteReady(stocks.find(s=>s.symbol===r.symbol))?"等待新报价":"监测中";
      return `<div class="rule"><div>${esc(label(r))}<small>${status}</small></div>
        ${!r.enabled?`<button data-rearm="${i}">重新启用</button>`:""}
        <button data-delete="${i}" aria-label="删除 ${esc(label(r))}">删除</button></div>`;
    }).join("");
    $("clear-history").hidden=!state.history.length;
    $("history").innerHTML=state.history.map(hit=>`<div>${esc(hit.text)}
      <small>报价时间 ${cnTime(hit.time,true)} · 北京</small></div>`).join("") || "<small>暂无触发记录</small>";
  }
  function open() {
    $("new-alert").reset();
    $("rule-message").textContent="";
    $("alert-stock").innerHTML=watch.map(symbol=>`<option>${esc(symbol)}</option>`).join("");
    if (watch.includes(current)) $("alert-stock").value=current;
    state.unread=0;
    persist();
    render();
    $("alerts").showModal();
  }
  $("alerts-open").onclick=$("ticker-alert").onclick=$("alert-banner").onclick=open;
  $("condition").onchange=$("alert-stock").onchange=sample;
  $("new-alert").onsubmit=event=>{
    event.preventDefault();
    const rule={symbol:$("alert-stock").value,kind:$("condition").value,value:$("threshold").valueAsNumber,enabled:true};
    const message=$("rule-message");
    if (!watch.includes(rule.symbol) || !Number.isFinite(rule.value) || rule.value<=0) return;
    if (state.rules.some(r=>label(r)===label(rule))) return message.textContent="已有相同条件，可在下方管理";
    state.rules.unshift(rule);
    persist();
    $("threshold").value="";
    message.textContent="提醒已保存，将从下次有效刷新开始检查";
    render();
  };
  $("rules").onclick=e=>{
    const {rearm,delete:index}=e.target.dataset;
    if (rearm!==undefined) state.rules[Number(rearm)].enabled=true;
    else if (index!==undefined) state.rules.splice(Number(index),1);
    else return;
    $("rule-message").textContent="";
    persist();
    render();
  };
  $("clear-history").onclick=()=>{
    state.history=[];
    state.unread=0;
    persist();
    render();
  };
  window.addEventListener("storage",event=>{
    if (event.key==="pulse.alerts" && event.newValue) {
      state=JSON.parse(event.newValue);
      drawStatus();
      if ($("alerts").open) render();
    }
  });
  document.addEventListener("quotes-updated",()=>{
    if (document.hidden) return;
    if (failed.has("stocks")) {
      if ($("alerts").open) render();
      return;
    }
    const triggered=[];
    for (const rule of state.rules) {
      const stock=stocks.find(s=>s.symbol===rule.symbol);
      if (!alertHit(rule,stock)) continue;
      rule.enabled=false;
      const value=percentage(rule.kind)?signed(stock.change_pct):`${fmt(stock.price,digits(stock))} ${stock.currency}`;
      triggered.push({time:stock.time,text:`${label(rule)}，当前 ${value}`});
    }
    if (triggered.length) {
      state.history=[...triggered,...state.history].slice(0,50);
      if (!$("alerts").open) state.unread=Math.min(state.history.length,state.unread+triggered.length);
      persist();
      if (read("notify",false) && window.Notification?.permission==="granted") {
        try { new Notification("Pulse Markets · 价格提醒",{body:triggered.map(t=>t.text).join("\n")}); }
        catch { toast("此浏览器无法发送桌面通知，请查看站内提醒"); }
      }
    }
    if ($("alerts").open) render();
  });
  const notify=$("desktop-notify");
  notify.hidden=!window.Notification;
  function notifyLabel() {
    notify.textContent=read("notify",false) && window.Notification?.permission==="granted"?"关闭桌面通知":"开启桌面通知";
  }
  notify.onclick=async()=>{
    if (read("notify",false) && Notification.permission==="granted") save("notify",false);
    else {
      const allowed=await Notification.requestPermission()==="granted";
      save("notify",allowed);
      if (!allowed) $("rule-message").textContent="浏览器未允许桌面通知，仍会保留站内提醒";
    }
    notifyLabel();
  };
  notifyLabel();
  drawStatus();
})();
