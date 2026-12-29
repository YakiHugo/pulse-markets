"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {alertHit,quoteReady}=require("../web/alerts.js");
const {agendaDay,upcomingEvents,calendarFile}=require("../web/agenda.js");

const stock={symbol:"AAPL",price:200,change_pct:3,time:"2027-01-04T11:30:00-05:00"};
const now=Date.parse("2027-01-05T00:35:00+08:00");
const rule={enabled:true,symbol:"AAPL",kind:"above",value:200};

test("price and daily percentage comparisons include equality",()=>{
  assert.ok(alertHit(rule,stock,now));
  assert.ok(alertHit({...rule,kind:"below"},stock,now));
  assert.ok(alertHit({...rule,kind:"gain",value:3},stock,now));
  assert.ok(alertHit({...rule,kind:"loss",value:2},{...stock,change_pct:-3},now));
  assert.ok(!alertHit({...rule,kind:"loss",value:2},stock,now));
  assert.ok(!alertHit({...rule,kind:"gain",value:3},{...stock,change_pct:null},now));
});

test("reject stale, future, absent and failed observations",()=>{
  assert.ok(quoteReady(stock,now+40*60000));
  assert.ok(!quoteReady(stock,now+41*60000));
  assert.ok(!quoteReady(stock,now-10*60000));
  for (const item of [null, {...stock,time:null},{...stock,failed:true},{...stock,price:NaN}])
    assert.ok(!alertHit(rule,item,now));
});

test("disabled, unrelated and invalid rules never trigger",()=>{
  for (const value of [{enabled:false},{symbol:"MSFT"},{value:-10},{value:0},{value:NaN}])
    assert.ok(!alertHit({...rule,...value},stock,now));
});

const meeting={id:"test",title:"利率决议",time:"2027-01-27T14:00:00-05:00",date:"2027-01-27",
  detail:"测试，中文".repeat(15),url:"https://example.org/calendar"};
const report={...meeting,id:"test2",time:null,title:"财报"};
test("Beijing rollover and an estimate with no known release time",()=>{
  assert.equal(agendaDay(meeting),"2027-01-28");
  assert.equal(agendaDay(report),"2027-01-27");
  assert.deepEqual(upcomingEvents([meeting,report],30,now),[report,meeting]);
  assert.deepEqual(upcomingEvents([meeting,report],7,now),[]);
  assert.deepEqual(upcomingEvents([meeting,report],7,Date.parse(meeting.time)),[report]);
});

test("ICS exports UTC times and floating dates, folding UTF-8 lines by octet",()=>{
  const file=calendarFile([meeting,report]);
  assert.match(file,/DTSTART:20270127T190000Z\r\n/);
  assert.match(file,/DTSTART;VALUE=DATE:20270127\r\n/);
  for (const line of file.split("\r\n")) assert.ok(Buffer.byteLength(line)<=75);
  assert.ok(file.replace(/\r\n /g,"").includes(meeting.detail));
});
