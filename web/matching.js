// 快讯与 RSS 共用。别名只用于查询传入的股票，不会向结果添加其他代码。
(() => {
  "use strict";

  const aliases = new Map();
  function company(symbols, ...names) {
    for (const symbol of symbols.split(" ")) aliases.set(symbol, names);
  }

  company("AAPL", "Apple", "苹果", "蘋果");
  company("MSFT", "Microsoft", "微软", "微軟");
  company("NVDA", "Nvidia", "英伟达", "英偉達", "辉达", "輝達");
  company("TSLA", "Tesla", "特斯拉");
  company("AMZN", "Amazon", "亚马逊", "亞馬遜");
  company("GOOG GOOGL", "Google", "Alphabet", "谷歌");
  company("META", "Meta Platforms", "Facebook", "脸书", "臉書");
  company("NFLX", "Netflix", "奈飞", "网飞", "網飛");
  company("AMD", "Advanced Micro Devices", "超威半导体", "超微半导体");
  company("INTC", "Intel", "英特尔", "英特爾");
  company("TSM", "TSMC", "Taiwan Semiconductor", "台积电", "台積電");
  company("QCOM", "Qualcomm", "高通");
  company("ORCL", "Oracle", "甲骨文");
  company("PLTR", "Palantir", "帕兰提尔");
  company("BRK.A BRK.B", "Berkshire Hathaway", "伯克希尔", "伯克希爾", "巴郡");
  company("JPM", "JPMorgan", "J.P. Morgan", "摩根大通");
  company("GS", "Goldman Sachs", "高盛");
  company("BAC", "Bank of America", "美国银行");
  company("V", "Visa", "维萨");
  company("KO", "Coca-Cola", "Coca Cola", "可口可乐");
  company("WMT", "Walmart", "沃尔玛");
  company("COST", "Costco", "好市多");
  company("DIS", "Disney", "迪士尼");
  company("COIN", "Coinbase");
  company("T", "AT&T", "美国电话电报");
  company("F", "Ford Motor", "福特汽车");
  company("AI", "C3.ai", "C3 AI");
  company("PDD", "Pinduoduo", "拼多多");
  company("BABA 09988.HK", "Alibaba", "阿里巴巴", "阿里");
  company("JD 09618.HK", "JD.com", "京东", "京東");
  company("BIDU 09888.HK", "Baidu", "百度");
  company("NTES 09999.HK", "NetEase", "网易", "網易");
  company("BILI 09626.HK", "Bilibili", "哔哩哔哩");
  company("NIO 09866.HK", "Nio", "蔚来", "蔚來");
  company("LI 02015.HK", "Li Auto", "理想汽车", "理想汽車");
  company("XPEV 09868.HK", "XPeng", "小鹏", "小鵬");
  company("00700.HK", "Tencent", "腾讯", "騰訊");
  company("03690.HK", "Meituan", "美团", "美團");
  company("01810.HK", "Xiaomi", "小米");
  company("01211.HK 002594.SZ", "BYD", "比亚迪", "比亞迪");
  company("01024.HK", "Kuaishou", "快手");
  company("09992.HK", "Pop Mart", "泡泡玛特", "泡泡瑪特");
  company("00005.HK", "HSBC", "汇丰", "滙豐", "匯豐");
  company("00388.HK", "HKEX", "港交所", "香港交易所");
  company("00941.HK", "China Mobile", "中国移动", "中國移動");
  company("01299.HK", "AIA Group", "友邦保险", "友邦保險");
  company("02318.HK 601318.SH", "Ping An Insurance", "中国平安", "中國平安");
  company("600519.SH", "Moutai", "茅台");
  company("000001.SZ", "Ping An Bank", "平安银行", "平安銀行");
  company("300750.SZ", "CATL", "宁德时代", "寧德時代");

  // 一两位的美股代码和易与正文混淆的单词，需要 $、交易所或美股后缀。
  const commonWords = new Set([
    "ALL", "AND", "ARE", "CAN", "FOR", "HAS", "NEW", "NOW", "ONE", "OUT", "THE", "YOU",
    "APP", "ARM", "CAT", "COIN", "COST", "GOLD", "LOW", "NET", "OPEN", "SHOP", "TEAM"
  ]);

  function symbolKey(code) {
    return code.toUpperCase()
      .replace(/^(HK|SH|SZ)\.?(\d+)$/, "$2.$1")
      .replace(/^(\d{1,4})\.HK$/, (_, digits) => digits.padStart(5, "0") + ".HK")
      .replace(/-([A-Z])$/, ".$1"); // BRK-B 和 BRK.B
  }

  function codesIn(text) {
    const codes = new Set();
    // 整个代码一起读取，避免把 $TSLA、BRK.B、600519.SZ 分别认成 T、BRK、600519.SH。
    const tokens = /(?:^|[^\w$@.])(?:(NASDAQ|NYSE|AMEX|US|HKEX|HK|SH|SZ)\s*:\s*)?(\$?)(\w+(?:[.-]\w+)*)/gi;
    for (const match of text.matchAll(tokens)) {
      const [, exchange, dollar, raw] = match;
      const market = exchange?.toUpperCase();
      // 行情源的 us 前缀区分大小写，以免截短以 US 开头的代码。
      const provider = /^us[A-Z]/.test(raw);
      let code = symbolKey(provider ? raw.slice(2) : raw);
      if (/^\d+$/.test(code)) {
        if (market) {
          code = symbolKey(`${code}.${market === "HKEX" ? "HK" : market}`);
        } else {
          // 省略后缀时只认完整位数；避免把金额、百分数当成股票。
          const end = match.index + match[0].length;
          if (dollar || /^\s*(?:[%元万亿]|美元|港元|USD\b|HKD\b|CNY\b)/i.test(text.slice(end))) continue;
          if (/^\d{5}$/.test(code)) code += ".HK";
          else if (/^[0356]\d{5}$/.test(code)) code += /^[56]/.test(code) ? ".SH" : ".SZ";
          else continue;
        }
      }
      if (/^\d{5}\.HK$|^\d{6}\.S[HZ]$/.test(code)) {
        codes.add(code);
        continue;
      }
      if (market && /^(HKEX|HK|SH|SZ)$/.test(market)) continue;
      const ticker = code.replace(/^US[.-]|\.(?:US|N|OQ|AM)$/g, "");
      if (!/^[A-Z][A-Z0-9.-]{0,7}$/.test(ticker)) continue;
      const explicit = dollar || market || provider || ticker !== code;
      if (explicit || (ticker.length >= 3 && !commonWords.has(ticker))) codes.add(ticker);
    }
    return codes;
  }

  function hasName(text, name) {
    const term = name.toUpperCase();
    // 汉字可以紧接正文，英文需要单词边界。按字面比较，行情名称可含正则特殊字符。
    for (let i = text.indexOf(term); i !== -1; i = text.indexOf(term, i + 1)) {
      if (/^\w/.test(term) && /[\w$@.]/.test(text.charAt(i - 1))) continue;
      if (/\w$/.test(term) && /^(?:[\w@]|\.\w)/.test(text.slice(i + term.length))) continue;
      return true;
    }
    return false;
  }

  function matchSymbols(stocks, text) {
    if (!Array.isArray(stocks) || typeof text !== "string" || !text) return [];
    const body = text.replace(/\b(?:https?:\/\/|www\.)[^\s<>，。！？；、]+/gi, " ")
      .normalize("NFKC").replace(/\s+/g, " ");
    const codes = codesIn(body);
    const upper = body.toUpperCase().replace(/\b(?:HKEX|NASDAQ|NYSE|AMEX)\s*:/g, " ");
    const matches = new Set();
    for (const stock of stocks) {
      if (typeof stock?.symbol !== "string" || !stock.symbol.trim()) continue;
      const key = symbolKey(stock.symbol);
      let name = typeof stock.name === "string" ? stock.name.normalize("NFKC").trim() : "";
      if (key.endsWith(".HK")) name = name.replace(/-[A-Z]+$/, "").trim();
      const validName = name.length >= 2 && !/^(?:[A-Za-z]{1,2}|\d+)$/.test(name) &&
        symbolKey(name) !== key;
      if (codes.has(key) || (validName && hasName(upper, name)) ||
          aliases.get(key)?.some(alias => hasName(upper, alias))) matches.add(stock.symbol);
    }
    return [...matches];
  }

  if (typeof window !== "undefined") window.matchSymbols = matchSymbols;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = matchSymbols;
    module.exports.matchSymbols = matchSymbols;
  }
})();
