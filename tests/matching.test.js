"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");
const { matchSymbols } = require("../web/matching.js");

const stocks = (...symbols) => symbols.map(symbol => ({ symbol }));

test("classic script exposes only window.matchSymbols and needs no DOM or loader", () => {
  const window = {};
  runInNewContext(readFileSync(require.resolve("../web/matching.js"), "utf8"), { window });
  assert.deepEqual(Object.keys(window), ["matchSymbols"]);
  assert.deepEqual([...window.matchSymbols(stocks("AAPL", "MSFT"), "微软")], ["MSFT"]);
});

test("public examples match by name in input order, without duplicates or mutations", () => {
  const symbols = ["AAPL", "MSFT", "00700.HK", "600519.SH", "000001.SZ"];
  const list = Object.freeze(stocks(...symbols, "AAPL").map(Object.freeze));
  assert.deepEqual(matchSymbols(list, "茅台、平安银行、腾讯控股及微软。苹果与苹果公司"), symbols);
  assert.deepEqual(matchSymbols(list, "Apple's Microsoft Tencent Kweichow Moutai Ping An Bank"), symbols);
  assert.deepEqual(matchSymbols(list, "Tesla"), []);
  assert.deepEqual(matchSymbols(list, "MSFT / msft"), ["MSFT"]);
});

test("one- and two-letter tickers and ambiguous words require explicit stock markers", () => {
  const list = stocks("A", "T", "AI", "ON", "IT", "NOW", "COST").map(s => ({ ...s, name: s.symbol }));
  assert.deepEqual(matchSymbols(list, "A T-shirt is ON sale now. It covers AI cost."), []);
  assert.deepEqual(matchSymbols(list, "＄ａ、NYSE: T、$AI、on.US、NASDAQ:IT、$NOW、$cost"),
    ["A", "T", "AI", "ON", "IT", "NOW", "COST"]);
  assert.deepEqual(matchSymbols(list, "AT&T / C3.ai / Costco"), ["T", "AI", "COST"]);
});

test("cashtags and ordinary codes must identify a whole token", () => {
  const list = stocks("A", "AA", "AAPL", "MS", "MSFT", "T", "TSLA");
  assert.deepEqual(matchSymbols(list, "美股$AAPL、$msft和TSLA上涨"), ["AAPL", "MSFT", "TSLA"]);
  assert.deepEqual(matchSymbols(list, "$AAPLX x$MSFT $TSLA2 AAPL_US QAAPL TSLAUSDT"), []);
  assert.deepEqual(matchSymbols(list, "US-AAPL | usMSFT | TSLA.OQ"), ["AAPL", "MSFT", "TSLA"]);
});

test("a share-class separator is literal, including when prefixed by a dollar sign", () => {
  const list = stocks("BRK", "BRK.A", "BRK.B", "B");
  for (const text of ["$BRK.B", "BRK-B", "brk.b.", "BRK.B.US"]) {
    assert.deepEqual(matchSymbols(list, text), ["BRK.B"], text);
  }
  assert.deepEqual(matchSymbols(list, "BRKXB $BRK.BZ $BRK.B.X BRKB BRK.B2"), []);
  assert.deepEqual(matchSymbols(list, "伯克希尔哈撒韦"), ["BRK.A", "BRK.B"]);
});

test("exchange suffixes, provider prefixes and full bare numeric codes", () => {
  const symbols = ["00700.HK", "600519.SH", "000001.SZ"];
  const list = stocks(...symbols);
  for (const text of ["$00700.HK、$600519.SH、$000001.SZ", "700.hk 600519.sh 000001.sz",
    "HK00700 sh600519 sz000001", "HKEX:0700 SH:600519 SZ:000001", "00700 / 600519 / 000001"]) {
    assert.deepEqual(matchSymbols(list, text), symbols, text);
  }
  assert.deepEqual(matchSymbols(list, "00700.SH 600519.SZ 000001.SH 00700.HKX 000001.SZ_2"), []);
});

test("exchange labels do not double as mentions of the exchange operator", () => {
  const list = stocks("00388.HK", "00700.HK");
  assert.deepEqual(matchSymbols(list, "HKEX:700"), ["00700.HK"]);
  assert.deepEqual(matchSymbols(list, "HKEX released its results"), ["00388.HK"]);
});

test("amounts, decimal fractions, partial codes and longer numbers do not match", () => {
  const list = stocks("00700.HK", "600519.SH", "000001.SZ");
  assert.deepEqual(matchSymbols(list, "$700, 0700, 700, $600519, 600519元, 00700.50, 0.000001"), []);
  assert.deepEqual(matchSymbols(list, "100700 6005190 1000001 600519abc a00700"), []);
});

test("aliases work for English RSS and simplified or traditional Chinese news", () => {
  const symbols = ["NVDA", "TSLA", "AMZN", "GOOGL", "META", "TSM", "09988.HK",
    "03690.HK", "01810.HK", "01211.HK"];
  const list = stocks(...symbols);
  assert.deepEqual(matchSymbols(list, "NVIDIA Tesla Amazon Alphabet Facebook TSMC Alibaba Meituan Xiaomi BYD"), symbols);
  assert.deepEqual(matchSymbols(list, "英伟达、特斯拉、亚马逊、谷歌、脸书、台積電、阿里巴巴、美團、小米與比亞迪"), symbols);
  assert.deepEqual(matchSymbols(stocks("BABA", "09988.HK"), "Alibaba"), ["BABA", "09988.HK"]);
  assert.deepEqual(matchSymbols(stocks("BABA", "09988.HK"), "$BABA"), ["BABA"]);
});

test("English names respect word boundaries and RSS links are not headlines", () => {
  const list = stocks("AAPL", "TSLA", "META", "INTC", "MSFT");
  assert.deepEqual(matchSymbols(list, "Pineapple Appleton Tesla2 metadata intelligence"), []);
  assert.deepEqual(matchSymbols(list, "https://example.org/MSFT?brand=Apple www.tesla.com"), []);
  assert.deepEqual(matchSymbols(list, "Apple.com https://example.org/TSLA，微软公布财报"), ["MSFT"]);
  assert.deepEqual(matchSymbols(list, "Appleton and APPLE's new model"), ["AAPL"]);
});

test("custom quote names are literal and may carry a Hong Kong listing suffix", () => {
  const list = [{ symbol: "01234.HK", name: "示例公司-SW" }, { symbol: "XYZ", name: "A+B (Lab)" }];
  assert.deepEqual(matchSymbols(list, "示例公司宣布收购 A+B (Lab)"), ["01234.HK", "XYZ"]);
  assert.deepEqual(matchSymbols(list, "示例及 AAAB Lab"), []);
});

test("missing names, failed quotes and malformed inputs are safe", () => {
  const list = [null, {}, { symbol: 123 }, { symbol: "" }, { symbol: "AAPL", failed: true }];
  assert.deepEqual(matchSymbols(list, "Apple"), ["AAPL"]);
  assert.deepEqual(matchSymbols(list, null), []);
  assert.deepEqual(matchSymbols(null, "Apple"), []);
  assert.deepEqual(matchSymbols([], "Apple"), []);
});
