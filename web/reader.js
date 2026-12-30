// All subscriptions and reading state live in this browser. No raw HTML from feeds.
(() => {
  "use strict";
  if (!live) {
    $("read-link").hidden = true;
    if (view==="reader") location.hash="overview";
    return;
  }
  const presets=boot.presets || {};
  const entries=new Map(), pending=new Map(), errors=new Set();
  const seen=new Set(read("read",[]));
  const saved=new Map(read("saved",[]).map(item=>[item.id,item]));
  const sources=new Map(read("sources",Object.entries(presets).slice(0,2)));
  let shelf="all", selected=null, shown=[], active=null;
  const narrow=matchMedia("(max-width: 960px)");
  const shelves={all:"全部文章",unread:"未读",saved:"收藏",watch:"自选相关"};
  const textOf=item=>[item.title,item.detail,item.source].join(" ");
  const byDate=(a,b)=>(b.time||"").localeCompare(a.time||"");

  function urlOf(value,feed=true) {
    try {
      const url=new URL(value);
      if (url.username || url.password || url.port || value.length>2048) return "";
      if (url.protocol!=="https:" && (feed || url.protocol!=="http:")) return "";
      if (feed && url.hash) return "";
      return url.href;
    } catch { return ""; }
  }
  function remember() {
    save("read",[...seen].slice(-3000));
    save("saved",[...saved.values()]);
    save("sources",[...sources]);
  }
  function library() {
    const unique=new Map();
    for (const [url,info] of entries) {
      for (const article of info.data.items) {
        if (!unique.has(article.url)) unique.set(article.url,{...article,feed:url,source:sources.get(url)});
      }
    }
    return [...unique.values()].sort(byDate);
  }
  function choose(list,id) {
    if (id==="saved") return [...saved.values()].sort(byDate);
    if (id==="unread") return list.filter(item=>!seen.has(item.id));
    if (id==="watch") return list.filter(item=>related(textOf(item)).length);
    return id==="all" ? list : list.filter(item=>item.feed===id);
  }
  function navRow(id,label,count) {
    return `<button data-shelf="${esc(id)}" class="${activeClass(id===shelf)}">
      <span>${esc(label)}</span><small>${errors.has(id)?"重试":count}</small></button>`;
  }
  const activeClass=on=>on?"active":"";
  function drawReader() {
    const list=library(), unread=choose(list,"unread");
    rssArticles=list;
    $("unread").hidden=!unread.length;
    $("unread").textContent=unread.length;
    $("shelves").innerHTML=Object.entries(shelves).map(([key,name])=>navRow(key,name,choose(list,key).length)).join("");
    $("sources").innerHTML=[...sources].map(([url,label])=>navRow(url,label,choose(unread,url).length)).join("");
    const lastUpdate=[...entries.values()].map(e=>e.at).sort().at(-1);
    $("feed-status").textContent=pending.size ? `正在更新 ${pending.size} 个源…` :
      errors.size ? `${errors.size} 个源未更新，点击来源重试。保留上次可用内容。` :
      lastUpdate ? `最近采集 ${cnTime(lastUpdate)} · 15 分钟缓存` : "点击 ＋ 添加订阅";
    const search=$("find-article").value.toLowerCase().trim();
    shown=choose(list,shelf).filter(item=>textOf(item).toLowerCase().includes(search));
    $("mark-list").disabled=!shown.some(item=>!seen.has(item.id));
    $("articles").innerHTML=shown.map((item,i)=>`
      <button data-entry="${i}" class="item ${seen.has(item.id)?"seen":""} ${activeClass(selected?.id===item.id)}">
        <span><i></i><b>${esc(item.source)}</b>${saved.has(item.id)?icon("bookmark"):""}
          <time>${cnTime(item.time)}</time></span>
        <strong>${esc(item.title)}</strong>
      </button>`).join("") || `<p class="empty">${pending.size?"正在读取订阅…":"当前没有匹配的文章"}</p>`;
    const item=selected||shown[0];
    const preview=$("preview");
    preview.classList.toggle("opened",!!selected);
    if (!item) {
      preview.innerHTML='<p class="empty">选择一篇文章查看摘要</p>';
      return;
    }
    const url=urlOf(item.url,false);
    preview.innerHTML=`<div class="reading-tools">
      <button id="back-to-list">← 返回列表</button>
      <button id="read-item">${icon("check")}${seen.has(item.id)?"标为未读":"标为已读"}</button>
      <button id="save-item" aria-pressed="${saved.has(item.id)}">${icon("bookmark")}${saved.has(item.id)?"已收藏":"收藏"}</button>
    </div>
    <div class="copy">
      <small>${esc(item.source)} · ${cnTime(item.time,true)} ${item.time?"北京时间":""}</small>
      <h1>${esc(item.title)}</h1>
      <p>${esc(item.detail || "此订阅仅提供标题，请打开来源网站阅读。")}</p>
      ${url?`<a class="add" href="${esc(url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">阅读原文 ↗</a>`:""}
    </div>`;
    $("back-to-list").onclick=()=>{ selected=null; drawReader(); };
    $("read-item").onclick=()=>{
      if (seen.has(item.id)) seen.delete(item.id);
      else seen.add(item.id);
      remember();
      drawReader();
    };
    $("save-item").onclick=()=>{
      if (saved.has(item.id)) saved.delete(item.id);
      else saved.set(item.id,item);
      remember();
      if (shelf==="saved" && !saved.has(item.id)) selected=null;
      drawReader();
    };
    const link=preview.querySelector("a");
    if (link) link.onclick=()=>{ seen.add(item.id); remember(); setTimeout(drawReader,0); };
  }

  function openItem(index) {
    if (!shown[index]) return;
    selected=shown[index];
    seen.add(selected.id);
    remember();
    drawReader();
    $("preview").scrollTop=0;
    if (!narrow.matches) $("articles").querySelector(".active")?.scrollIntoView({block:"nearest"});
  }
  function resetList() {
    selected=null;
    $("articles").scrollTop=0;
    drawReader();
  }
  $("reader").addEventListener("click",event=>{
    const button=event.target.closest("button");
    if (!button) return;
    const {entry,shelf:id}=button.dataset;
    if (entry!==undefined) openItem(Number(entry));
    if (id) {
      shelf=id;
      if (errors.has(id)) load(id);
      resetList();
    }
  });
  $("find-article").oninput=resetList;
  $("mark-list").onclick=()=>{
    const unread=shown.filter(i=>!seen.has(i.id)).map(i=>i.id);
    unread.forEach(id=>seen.add(id));
    remember();
    resetList();
    toast(`已标记 ${unread.length} 篇`,()=>{
      unread.forEach(id=>seen.delete(id));
      remember();
      drawReader();
    });
  };
  document.addEventListener("keydown",e=>{
    if (view!=="reader" || e.ctrlKey || e.altKey || e.metaKey || document.querySelector("dialog[open]") || e.target.matches("input,select")) return;
    if (e.key==="Escape") { selected=null; drawReader(); }
    if (e.key.toLowerCase()==="s") $("save-item")?.click();
    if (e.key==="j" || e.key==="k") {
      const index=shown.findIndex(item=>item.id===selected?.id);
      openItem(index<0?0:index+(e.key==="j"?1:-1));
    }
  });

  async function load(url,adding=false) {
    if (pending.has(url)) return;
    const controller=new AbortController();
    pending.set(url,controller);
    const timer=setTimeout(()=>controller.abort(),18000);
    drawReader();
    try {
      const response=await fetch("/api/feed",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({url}),signal:controller.signal});
      const info=await response.json();
      if (!response.ok || !info.data || pending.get(url)!==controller) throw Error();
      if (adding) {
        sources.set(url,presets[url] || info.data.title);
        shelf=url;
        selected=null;
        $("find-article").value="";
        remember();
      }
      entries.set(url,info);
      captureEvents(info.data.items.map(item=>({...item,source:sources.get(url)})),"rss");
      if (info.failed) errors.add(url);
      else errors.delete(url);
      return true;
    } catch {
      if (sources.has(url)) errors.add(url);
      return false;
    } finally {
      clearTimeout(timer);
      if (pending.get(url)===controller) pending.delete(url);
      drawReader();
    }
  }
  function refreshFeeds() {
    if (!document.hidden) for (const url of sources.keys()) load(url);
  }
  function options() {
    const rows=new Map([...Object.entries(presets),...sources]);
    $("feed-options").innerHTML=[...rows].map(([url,title])=>`
      <div><span title="${esc(url)}">${esc(title)}<small>${esc(new URL(url).hostname)}</small></span>
      <button data-sub="${esc(url)}">${sources.has(url)?"取消订阅":"订阅"}</button></div>`).join("");
    all("#import-list button").forEach(button=>button.hidden=sources.has(button.dataset.sub));
  }
  $("manage-feeds").onclick=()=>{
    options();
    $("sub-result").textContent="";
    $("import-list").hidden=true;
    $("subscriptions").showModal();
  };
  async function add(raw) {
    const url=urlOf(raw.trim());
    const result=$("sub-result");
    if (!url) return result.textContent="请输入不含凭据的 HTTPS 订阅链接";
    if (sources.has(url)) return result.textContent="已订阅此来源";
    if (sources.size>=12) return result.textContent="已达到 12 个来源上限";
    if (active) return;
    active=url;
    result.textContent="正在验证订阅…";
    const ok=await load(url,true);
    active=null;
    if (ok) {
      $("feed-url").value="";
      result.textContent=`已订阅 ${sources.get(url)}`;
      options();
    } else result.textContent="无法读取。请使用直达的 RSS / Atom 地址。站点限流、重定向或 DNS 返回内网及保留地址也会导致失败。";
  }
  $("subscribe").onsubmit=e=>{ e.preventDefault(); add($("feed-url").value); };
  $("subscriptions").addEventListener("click",event=>{
    const url=event.target.closest("[data-sub]")?.dataset.sub;
    if (!url || active) return;
    if (!sources.has(url)) return add(url);
    pending.get(url)?.abort();
    pending.delete(url);
    sources.delete(url);
    entries.delete(url);
    errors.delete(url);
    if (shelf===url) shelf="all";
    $("sub-result").textContent="已取消订阅，收藏仍保留";
    remember();
    options();
    resetList();
  });

  // Import is a preview, with a separate opt-in for each network request.
  $("export-opml").onclick=()=>{
    const nodes=[...sources].map(([url,label])=>
      `<outline type="rss" text="${esc(label)}" xmlUrl="${esc(url)}"/>`).join("\n");
    const xml=`<?xml version="1.0" encoding="UTF-8"?><opml version="2.0"><head><title>Pulse Markets</title></head><body>${nodes}</body></opml>`;
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([xml],{type:"application/xml"}));
    link.download="pulse.opml";
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  $("import-opml").onclick=()=>$("opml-file").click();
  $("opml-file").onchange=async event=>{
    const file=event.target.files[0];
    if (!file) return;
    event.target.value="";
    const list=$("import-list");
    list.hidden=true;
    try {
      if (file.size>262144) throw Error();
      const text=await file.text();
      if (/<!DOCTYPE|<!ENTITY/i.test(text)) throw Error();
      const doc=new DOMParser().parseFromString(text,"application/xml");
      if (doc.documentElement.nodeName!=="opml" || doc.querySelector("parsererror")) throw Error();
      const urls=new Set([...doc.querySelectorAll("outline[xmlUrl]")].map(el=>urlOf(el.getAttribute("xmlUrl"))));
      list.innerHTML=[...urls].filter(url=>url&&!sources.has(url)).slice(0,50).map(url=>
        `<button data-sub="${esc(url)}">＋ ${esc(url)}</button>`).join("");
      list.hidden=false;
      $("sub-result").textContent=list.children.length?"选择链接逐一订阅，最多展示 50 条":"没有新的 HTTPS 订阅";
    } catch { $("sub-result").textContent="请选择 256 KB 以内的有效 OPML 文件"; }
  };
  window.addEventListener("hashchange",drawReader);
  document.addEventListener("quotes-updated",()=>{ if (view==="reader") drawReader(); });
  $("refresh").addEventListener("click",refreshFeeds);
  setInterval(()=>{ if (Number($("cadence").value)) refreshFeeds(); },900000);
  document.addEventListener("visibilitychange",()=>{
    if (!document.hidden && Number($("cadence").value)) refreshFeeds();
  });
  drawReader();
  refreshFeeds();
})();
