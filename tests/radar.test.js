"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {screenMatch,sectorBreadth,movingAverage,compareValues,dailySignals}=require("../web/radar.js");
const {eventKind,collectVersions,estimateSnapshot,epsDifference}=require("../web/events.js");

test("breadth excludes failed, unpaired or absent observations per period",()=>{
  const rows=[
    {ret1:2,rel1:3,ma50:10,close:11},
    {ret1:-.5,rel1:.5,ma50:null,close:2},
    {ret1:0,rel1:1,ma50:11,close:11},
    {ret1:3,rel1:4,failed:true},
    {ret1:4,rel1:null},
  ];
  assert.deepEqual(sectorBreadth(rows,1),{covered:3,up:1,down:1,stronger:3,above:1,maCount:2});
  assert.equal(sectorBreadth(rows,20).covered,0);
});

test("MA uses history before left edge, gaps and missing values stay unranked",()=>{
  assert.deepEqual(movingAverage([1,2,3,4].map(price=>["",price]),3),[null,null,2,3]);
  for (const direction of [-1,1]) {
    const sorted=[null,2,null,1].sort((a,b)=>compareValues(a,b,direction));
    assert.deepEqual(sorted,direction===1?[1,2,null,null]:[2,1,null,null]);
  }
});

test("use the local market date, even after Beijing midnight; screen partial bars explicitly",()=>{
  const time="2026-10-12T15:30:00-04:00",now=Date.parse(time);
  const metrics={date:time.slice(0,10),ma50:100,close:102,rvol20:1.5,intraday:true,ret5:1,ret20:-1};
  const item={time,metrics};
  const valid=dailySignals(item,false,now);
  assert.ok(valid.intraday);
  assert.ok(screenMatch(valid,"above"));
  assert.ok(screenMatch(valid,"volume"));
  assert.ok(!screenMatch(valid,"strength"));
  for (const fields of [{failed:true},{metrics:null},{barsFailed:true},{time:null},{time:"2026-10-11"}]) {
    assert.deepEqual(dailySignals({...item,...fields},false,now),{});
  }
  assert.deepEqual(dailySignals(item,false,now+5*86400000),{});
  assert.deepEqual(dailySignals(item,true,now),{});
  assert.ok(!screenMatch({},"below"));
});

test("archive freezes first receipt, excludes reader state and preserves reversions",()=>{
  const row={source:"Feed",url:"https://example.org/1",title:"回购股份",feed:"hidden",id:"opaque"};
  const a=collectVersions([],[row],"rss","A");
  assert.equal(a[0].kind,"回购");
  assert.equal(a[0].time,null);
  assert.equal(a[0].feed,undefined);
  assert.equal(a[0].id,undefined);
  assert.equal(collectVersions(a,[row],"rss","B"),a);
  const b=collectVersions(a,[{...row,title:"更正"}],"rss","C");
  const c=collectVersions(b,[row],"rss","D");
  assert.deepEqual(c.map(r=>r.captured_at),["D","C","A"]);
  assert.equal(eventKind({title:"央行开展逆回购"}),"宏观");
  assert.equal(eventKind({title:"财报后上调业绩指引"}),"指引");
});

test("versions are bounded and unsafe links discarded",()=>{
  const rows=Array.from({length:550},(_,i)=>({url:`https://example.org/${i}`,title:"A",source:"Example"}));
  const saved=collectVersions([],rows,"news","A");
  assert.equal(saved.length,500);
  assert.equal(collectVersions(saved,[{...rows[0],url:"javascript:fake"}],"news","B"),saved);
});

test("EPS revisions do not borrow the estimated publication date, missing data stays missing",()=>{
  const row={symbol:"DEMO",date:"2026-10-19",url:"https://example.org/d",
    estimate:{eps:-.5,previous:null,provider:"Zacks Investment Research",analysts:3}};
  const one=estimateSnapshot(row);
  assert.equal(estimateSnapshot({...row,estimate:null}),null);
  assert.match(one.url,/#estimate-2026-10-19$/);
  const initial=collectVersions([],[one],"estimate","A");
  assert.equal(initial[0].time,null);
  assert.deepEqual(initial[0].symbols,["DEMO"]);
  const next=estimateSnapshot({...row,estimate:{...row.estimate,eps:0}});
  assert.equal(collectVersions(initial,[next],"estimate","B").length,2);
  assert.equal(epsDifference({actual:-.25,consensus:-.5}),.25);
  assert.equal(epsDifference({actual:0,consensus:null}),null);
});
