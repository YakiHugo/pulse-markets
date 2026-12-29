# Pulse Markets

在本机浏览器查看美股、港股、沪深行情、宏观指标和财经快讯。用 RSS 阅读器跟进央行公告，按自选股代码或名称筛选消息。后端使用 Python 标准库，前端使用原生 JavaScript 和 SVG。

## 快速启动

需要 Python 3.11+、系统时区数据库和现代浏览器。macOS 或 Linux 可直接运行以下命令。

```sh
git clone https://github.com/YakiHugo/pulse-markets.git
cd pulse-markets
python3 -m pulse --open
```

也可以在 Mac 上双击 `Pulse.command`。打开 [本机看板](http://127.0.0.1:8787/)，保持终端开启。按 `Control+C` 停止服务。如果端口已占用，改用 `python3 -m pulse --port 8788 --open`。本服务只监听 `127.0.0.1`，适合个人在本机使用。

## 使用看板

- **市场总览**　选择宏观卡片或股票行即可切换主图。股票支持折线、日 K 线、放大和左右方向键逐日查看。右上角可调整涨跌配色和刷新间隔。
- **自选行情**　最多添加 24 个代码，例如 `AAPL`、`00700.HK`、`600519.SH`、`000001.SZ`。列表支持按市场筛选及排序。跨市场价格、成交额均以原币表示。
- **宏观数据**　查看最新数值、观测日期和来源链接。变化量对比上一有效观测，缺失月份会跳过。1 bp 为 0.01 个百分点。
- **财经快讯**　按重要程度、来源、关键词和类别筛选。自选关联匹配股票代码和名称，可能遗漏别名或误匹配同名词。点击来源核对原文。
- **RSS 订阅**　默认订阅[美联储](https://www.federalreserve.gov/feeds/press_all.xml)和[欧洲央行](https://www.ecb.europa.eu/rss/press.html)。点击 `＋` 管理订阅或从 OPML 文件选择地址。点开文章标为已读，按 `J` / `K` 切换文章，按 `S` 收藏。仅含标题的源需打开原文。取消订阅会保留收藏。

## 数据和刷新

| 模块 | 公开来源 | 更新方式 |
| --- | --- | --- |
| 股价与日线 | 腾讯财经 | 可见页面默认每 30 秒请求报价，前复权日线缓存 15 分钟。报价按北京时间显示，日线按交易所日期显示，含盘中值 |
| 美债、美元指数、在岸人民币汇率、黄金期货、WTI、VIX | Yahoo Finance | 日线含盘中值，缓存 5 分钟 |
| 美国 CPI 同比、失业率 | [美国劳工统计局](https://www.bls.gov/developers/) | 月频，缓存 6 小时。以未季调 CPI-U 和上年同月计算 CPI 同比，失业率用季调数 |
| 快讯 | [方程式新闻](https://eqn.news/api-docs.md)、[华尔街见闻](https://wallstreetcn.com/live/global) | 每次各取最近一页，去重并过滤部分高频监测消息，合并后最多 60 条。分类与重要性按规则判断 |
| 订阅 | RSS 2.0、Atom | 最多 12 个来源，每源最近 30 条，缓存 15 分钟。刷新失败保留已有内容 |

数据直接取自各提供方，可能延迟、限流、缺失或调整接口。使用时请遵守各来源的条款。无需配置 API 密钥。页面关闭时没有后台采集。

运行 `python3 -m pulse --snapshot` 可生成本机静态快照。双击 `web/index.html` 查看示例股票、宏观指标和快讯。个性化列表与 RSS 需要启动本地服务。

## 隐私与订阅限制

自选、订阅地址、收藏和阅读记录存于当前浏览器的本地站点存储，换端口或浏览器会使用不同存储。清除站点数据会删除这些记录。数据请求会向相应提供方发送公开代码或订阅 URL。OPML 包含订阅地址，导出后请自行保管。

仅接受无需登录的 HTTPS 订阅直链，使用 443 端口。单次响应最多 1 MiB，拒绝重定向、压缩响应和 XML DTD。自定义源的 DNS 结果必须全部为公网地址，连接固定在已解析地址上并校验 TLS 主机名。部分网络代理会分配模拟地址，导致自定义源被拒绝。只有代码中完整匹配的预设 URL 允许使用 `198.18.0.0/15` 模拟地址。美国劳工统计局的可选 RSS 可能返回 403，宏观数据使用独立 API。

## 开发与验证

```sh
python3 -m unittest discover
```

测试使用合成响应和本机回环服务，不依赖上游在线。交互设计参考 [TradingView 的自选列表](https://www.tradingview.com/support/solutions/43000745825-mastering-the-tradingview-watchlists/)、[Miniflux 阅读与收藏](https://miniflux.app/features.html)和 [FreshRSS 的 OPML 工作流](https://github.com/FreshRSS/FreshRSS)。
