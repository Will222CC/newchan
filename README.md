# A股三数据源统一API接口

> 版本: v1.0 | 日期: 2026-08-19 | 作者: A股首席策略分析师

---

## 一、文件清单

| 文件 | 说明 | 大小 |
|------|------|------|
| `a_stock_data_apis.py` | **核心模块**，封装三个数据源API | ~23KB |
| `batch_market_scan.py` | **示例脚本**，盘前全市场批量扫描 | ~7KB |
| `README.md` | 本文档 | - |

---

## 二、快速开始

### 1. 安装依赖

```bash
pip install pandas requests
```

### 2. 引入模块

```python
from a_stock_data_apis import TencentQuoteAPI, SinaKLineAPI, EastMoneyTrendsAPI
```

### 3. 一行代码获取数据

```python
# 腾讯：批量获取实时行情
tencent = TencentQuoteAPI()
df = tencent.get_batch_quotes(['sh600519', 'sz000001', 'sz300750'])

# 新浪：获取历史K线
sina = SinaKLineAPI()
df_kline = sina.get_daily_kline('sh600519', num=500)

# 东财：获取1分钟分时
em = EastMoneyTrendsAPI()
df_trend = em.get_minute_trends('1.600519', num=240)
```

---

## 三、接口详解

### 3.1 腾讯实时行情 `TencentQuoteAPI`

**接口地址**: `http://qt.gtimg.cn/q=代码1,代码2,...`

**核心能力**:
- 批量请求：400只/批次（保守值，生产环境可测800）
- 88个字段：含买卖5档、PE/PB、市值、涨跌停价、量比、振幅等
- 秒级实时：适合盘中监控

**关键字段映射**:

| 字段名 | 索引 | 说明 |
|--------|------|------|
| `price` | 3 | 现价 |
| `close_yesterday` | 4 | 昨收 |
| `open` | 5 | 今开 |
| `volume` | 6 | 成交量（手） |
| `high` | 33 | 最高 |
| `low` | 34 | 最低 |
| `change` | 31 | 涨跌额 |
| `change_pct` | 32 | 涨跌幅% |
| `turnover` | 38 | 换手率% |
| `pe_ttm` | 39 | 市盈率（TTM） |
| `pb` | 44 | 市净率 |
| `mkt_cap_float` | 45 | 流通市值（万） |
| `mkt_cap_total` | 46 | 总市值（万） |
| `limit_up` | 48 | 涨停价 |
| `limit_down` | 49 | 跌停价 |
| `volume_ratio` | 57 | 量比 |
| `amplitude` | 61 | 振幅% |

**主要方法**:

```python
api = TencentQuoteAPI(batch_size=400)

# 批量获取（支持4000+只分批次）
df = api.get_batch_quotes(['sh600519', 'sz000001', ...])

# 获取核心指数快照
df_index = api.get_index_quotes()

# 获取重点ETF行情
df_etf = api.get_etf_quotes()
```

**代码格式支持**:
- `sh600519` / `sz000001` / `bj430047`（标准格式）
- `600519` / `000001`（纯数字，自动推断市场）

---

### 3.2 新浪历史K线 `SinaKLineAPI`

**接口地址**: `https://quotes.sina.cn/cn/api/quotes.php`

**核心能力**:
- 日线数据：硬上限10000条
- 包含MA均线：默认MA5，可自定义MA周期
- JSON格式：结构化易解析

**返回字段**:

| 字段 | 说明 |
|------|------|
| `date` | 日期 |
| `open` | 开盘价 |
| `high` | 最高价 |
| `low` | 最低价 |
| `close` | 收盘价 |
| `volume` | 成交量（手） |
| `amount` | 成交额 |
| `ma5` | 5日均线 |

**主要方法**:

```python
sina = SinaKLineAPI()

# 获取单股日线
df = sina.get_daily_kline('sh600519', num=500, ma=[5, 10, 20])

# 批量获取多股
results = sina.get_multiple_klines(['sh600519', 'sz000001'], num=250)
```

---

### 3.3 东财1分钟分时 `EastMoneyTrendsAPI`

**接口地址**: `https://push2.eastmoney.com/api/qt/stock/trends2/get`

**核心能力**:
- 1分钟OHLC：当日约256条（4小时交易时间）
- 实时推送：盘中可用
- 多周期聚合：1分钟 → 5/15/30/60分钟

**返回字段**:

| 字段 | 说明 |
|------|------|
| `time_str` | 时间（如 "09:30"） |
| `price` | 现价 |
| `avg_price` | 均价 |
| `change_pct` | 涨跌幅% |
| `volume` | 成交量 |
| `amount` | 成交额 |
| `datetime` | 完整时间戳 |

**主要方法**:

```python
em = EastMoneyTrendsAPI()

# 获取1分钟数据
df_1min = em.get_minute_trends('1.600519', num=256)

# 聚合为5分钟K线
df_5min = em.resample_to_ohlc(df_1min, period='5min')

# 一次获取多周期
results = em.get_multi_period('1.600519', periods=['5min', '15min', '60min'])
# 返回: {'1min': df1, '5min': df5, '15min': df15, '60min': df60}
```

**代码格式**:
- 东财格式：`1.600519`（沪A）、`0.000001`（深A）
- 标准格式：`sh600519` / `sz000001`（自动转换）
- 纯数字：`600519`（自动推断市场）

---

## 四、典型使用场景

### 场景1：盘前全市场扫描（B1筛选）

```python
from a_stock_data_apis import TencentQuoteAPI

api = TencentQuoteAPI(batch_size=400)

# 加载全市场代码（约4000+只）
codes = [...]  # 从文件加载或动态生成

# 分批扫描（约10轮）
df = api.get_batch_quotes(codes)

# 筛选条件：涨幅>5%、换手>3%、量比>2
hot_stocks = df[
    (df['change_pct'] > 5) &
    (df['turnover'] > 3) &
    (df['volume_ratio'] > 2)
]
```

### 场景2：个股深度分析（腾讯+新浪组合）

```python
from a_stock_data_apis import TencentQuoteAPI, SinaKLineAPI

tencent = TencentQuoteAPI()
sina = SinaKLineAPI()

# 腾讯：获取基本面快照（PE/PB/市值/买卖盘）
snapshot = tencent.get_batch_quotes(['sh600519'])

# 新浪：获取历史K线（长期趋势）
kline = sina.get_daily_kline('sh600519', num=500, ma=[5, 10, 20, 60])

# 结合分析：估值+趋势+资金流向
```

### 场景3：盘中1分钟监控（缠论结构）

```python
from a_stock_data_apis import EastMoneyTrendsAPI

em = EastMoneyTrendsAPI()

# 获取1分钟数据
df = em.get_minute_trends('1.600519', num=240)

# 聚合多周期
for period in ['5min', '15min', '60min']:
    df_ohlc = em.resample_to_ohlc(df, period=period)
    # 计算MACD、KDJ等指标...
    # 识别笔、线段、中枢...
```

---

## 五、数据整合建议

| 需求 | 推荐接口组合 | 原因 |
|------|-------------|------|
| 盘前全市场扫描 | **腾讯** | 400只/批，88字段最全，10轮覆盖全市场 |
| 个股深度分析 | **腾讯+新浪** | 腾讯补基本面，新浪补历史K线 |
| 盘中实时监控 | **东财+腾讯** | 东财1分钟走势，腾讯买卖盘 |
| 收盘后复盘 | **新浪+腾讯** | 新浪历史回溯，腾讯当日快照 |
| 缠论/多周期分析 | **东财** | 唯一提供当日1分钟OHLC |

---

## 六、注意事项

1. **批量上限**: 腾讯接口建议保守按400只/批次设计，URL过长可能被拦截
2. **请求频率**: 全市场扫描约10轮，建议轮间延迟0.2-0.5秒，避免触发风控
3. **数据时效**: 
   - 腾讯：秒级实时（盘中）
   - 东财：1分钟延迟（盘中）
   - 新浪：日线T+1完整
4. **编码问题**: 腾讯返回GBK编码，模块已自动处理
5. **异常处理**: 所有方法已内置try-except，单只失败不影响整体

---

## 七、版本记录

| 版本 | 日期 | 更新内容 |
|------|------|----------|
| v1.0 | 2026-08-19 | 初始版本，整合腾讯/新浪/东财三接口 |

---

## 八、关联记忆体系

```
[工具·G2-3 腾讯实时行情接口V1.0]  ← 新增
接口：http://qt.gtimg.cn/q=代码1,代码2,...
批量上限：400只/请求（保守值）
返回格式：v_代码="1~名称~代码~现价~...~88字段"
关键字段：[3]现价 [4]昨收 [5]今开 [6]成交量 [31]涨跌额 [32]涨跌幅%
         [33]最高 [34]最低 [38]换手率 [39]市盈 [45]流通市值 [48]涨停价 [49]跌停价
使用场景：①盘前全市场快照扫描；②快速获取买卖5档与估值指标
注意：无历史K线，无1分钟分时，需与G2-1/G2-2互补
关联：B2 + G2-1 + G2-2
```
