# IntradayAnalyzer v2.1 全系统PRD — 数据×模块×加速架构

## 一、现状诊断

### 1.1 数据-模块断层：字段名不匹配

**核心问题**：快照数据字段名为英文，但20+分析模块期望中文字段名，导致大量模块无法直接运行。

| 快照实际字段 | 模块期望字段 | 影响模块 |
|:-------------|:-------------|:---------|
| `change_pct` | `涨跌幅` | 全部20+模块 |
| `price` | `现价` | Patterns, Gaps, Breadth, Chips, IntradayMomentum, CostDeviation |
| `amount` | `成交额(亿)` | CapitalFlow, SectorRotation, Breadth, Chips |
| `turnover` | `换手率` | SectorRotation, CapitalFlow, Breadth, Chips, LimitUpLadder |
| `high` | `最高价` | Patterns, Gaps, Breadth, Chips, IntradayMomentum, CostDeviation |
| `low` | `最低价` | Patterns, Gaps, Breadth, Chips, IntradayMomentum, CostDeviation |
| `open` | `开盘价` | Gaps, Patterns, IntradayMomentum, CostDeviation |
| `amplitude` | `振幅` | Patterns, IntradayMomentum |
| `volume_ratio` | `量比` | LimitUpLadder, CapitalFlow |
| `mkt_cap_total` | `流通市值(亿)` | CapTier, SectorRotation, CapitalFlow |
| `pe_ttm` | `PE(TTM)` | SectorRotation, Valuation |
| `pb` | `PB` | Valuation |
| `avg_price` | `均价` | CostDeviation |
| `bid1_price` | `买一价` | OrderBook |
| `ask1_price` | `卖一价` | OrderBook |
| — | `昨收` | Gaps, LimitUpLadder, Breadth, Chips, IntradayMomentum |
| — | `板块` | SectorRotation, CapitalFlow, Breadth, Chips, Patterns, Gaps, IntradayMomentum, CostDeviation |
| — | `市值档` | CapTier, SectorRotation, CapitalFlow, Breadth, Chips, CostDeviation |
| — | `外盘` | CapitalFlow |
| — | `内盘` | CapitalFlow |
| — | `price_position` | Patterns |
| — | `avg_cost` | CostDeviation |

**结论**：必须先建立 **字段映射层（FieldMapper）**，将快照英文字段映射为模块期望的中文字段，才能让20+模块真正可用。

---

## 二、数据源全景

### 2.1 L1 本地数据（已可用）

| 数据源 | 路径 | 字段 | 更新频率 | 记录数 | 可靠性 |
|:-------|:-----|:-----|:---------|:-------|:-------|
| **盘中快照** | `market_data/YYYY/MM/DD/snapshots/snapshot_*.parquet` | name, _raw_code, change_pct, price, amount, turnover, volume_ratio, amplitude, high, low, open, pe_ttm, pb, bid1_price, ask1_price, avg_price, mkt_cap_total, share_total | 15分钟 | 5000+/快照 | ⭐⭐⭐⭐⭐ |
| **历史日终** | `market_data/YYYY/MM/DD/YYYYMMDD.parquet` | 同快照 + 昨收 + 更多财务字段 | 日终 | 5000+/日 | ⭐⭐⭐⭐⭐ |
| **板块映射** | `market_data/cache/sector_mapping.pkl` | _raw_code, concepts_list | 日终 | ~5000 | ⭐⭐⭐⭐⭐ |
| **历史K线** | `market_data/cache/historical/history_all.pkl` | 个股历史K线(日/周/月) | 日终 | 多股多日 | ⭐⭐⭐⭐⭐ |
| **涨停历史** | `market_data/limit_up_history.db` | date, code, name, change_pct, board | 日终 | 多日 | ⭐⭐⭐⭐⭐ |
| **板块指数** | `market_data/YYYY/MM/DD/snapshots/` 中的板块指数 | name, _raw_code, change_pct, price | 15分钟 | ~50 | ⭐⭐⭐⭐⭐ |

### 2.2 L2 内存缓存（运行时构建）

| 缓存类型 | 内容 | TTL | 用途 |
|:---------|:-----|:----|:-----|
| 快照数据池 | 最近N个快照DataFrame | 盘中持续 | 增量对比 |
| 板块映射字典 | code→concepts | 日终刷新 | 板块分析 |
| 历史K线字典 | code→K线DataFrame | 日终刷新 | 趋势计算 |
| 涨停历史字典 | date→涨停列表 | 日终刷新 | 连板计算 |
| 计算结果缓存 | 模块输出结果 | 15分钟 | 避免重复计算 |

### 2.3 L3 在线API（网络依赖）

| API | 来源 | 字段 | 可靠性 | 用途 |
|:----|:-----|:-----|:-------|:-----|
| 腾讯实时行情 | `qt.gtimg.cn` | 实时价格/涨跌/成交量 | ⭐⭐⭐⭐ | 快照采集 |
| 新浪行情 | `hq.sinajs.cn` | 实时行情 | ⭐⭐⭐ | 备用 |
| 东财API | `push2.eastmoney.com` | K线/资金流向/财务 | ⭐⭐⭐ | K线补充 |

### 2.4 L4 pytdx（需安装easy_tdx）

| 数据类型 | 通达信接口 | 字段 | 可靠性 | 用途 |
|:---------|:-----------|:-----|:-------|:-----|
| 历史K线 | `get_security_bars` | open, high, low, close, volume | ⭐⭐⭐⭐ | TrendEngine |
| 除权除息 | `get_xdxr_info` | 分红/配股/送转 | ⭐⭐⭐⭐ | 复权计算 |
| 财务数据 | `get_finance_info` | 资产负债表/利润表/现金流 | ⭐⭐⭐ | FinancialQuality |
| 板块成分 | `get_block_info` | 板块-个股映射 | ⭐⭐⭐⭐ | SectorRadar补充 |
| 资金流向 | `get_money_flow` | 超大单/大单/中单/小单 | ⭐⭐⭐ | FundFlowModule |
| 逐笔数据 | `get_transaction_data` | 逐笔成交 | ⭐⭐ | 高频分析 |

---

## 三、模块可用性矩阵

### 3.1 直接可用（无需额外数据）

| 模块 | 功能 | 依赖字段 | 数据需求 | 状态 |
|:-----|:-----|:---------|:---------|:----:|
| **MacroEngine** | 宏观情绪+指数+涨停跌停 | change_pct, price, amount, _raw_code, name | L1快照 | ✅ |
| **SectorRadar** | 板块雷达 | change_pct, amount + 板块映射 | L1快照 + 板块缓存 | ✅ |
| **AbnormalDetector** | 异动探测 | change_pct, turnover, volume_ratio, amplitude | L1快照 | ✅ |
| **SentimentScorer** | 情绪评分 | MacroEngine输出 | 上游结果 | ✅ |
| **WatchlistGenerator** | 观察清单 | change_pct, price, turnover, volume_ratio, high, low | L1快照 + 昨日 | ✅ |
| **StrategyGenerator** | 策略生成 | 上游模块输出 | 上游结果 | ✅ |
| **DynamicSectorScanner** | 动态板块扫描 | change_pct + 板块映射 | L1快照 + 板块缓存 | ✅ |
| **AlertDetector** | 预警探测 | change_pct, price, amount, name | L1快照 | ✅ |
| **CapTierModule** | 市值分层 | mkt_cap_total → 市值档 | L1快照 | ⚠️需预处理 |
| **CostDeviationModule** | 成本偏离 | avg_price, price | L1快照 | ⚠️需字段映射 |

### 3.2 需字段映射后可用（有数据，字段名不匹配）

| 模块 | 功能 | 缺失映射 | 解决方式 | 预计工时 |
|:-----|:-----|:---------|:---------|:--------:|
| **PatternsModule** | K线形态 | 涨跌幅→change_pct, 现价→price, 最高价→high, 最低价→low, 开盘价→open | FieldMapper | 1h |
| **GapsModule** | 开盘缺口 | 开盘价→open, 昨收→需计算, 涨跌幅→change_pct | FieldMapper + 昨收计算 | 1h |
| **IntradayMomentum** | 日内动能 | 开盘价→open, 最高价→high, 最低价→low, 现价→price, 昨收→需计算 | FieldMapper + 昨收计算 | 1h |
| **BreadthModule** | 市场宽度 | 最高价→high, 最低价→low, 昨收→需计算, 现价→price, 开盘价→open | FieldMapper + 昨收计算 | 1h |
| **ChipsModule** | 筹码结构 | 最高价→high, 最低价→low, 昨收→需计算, 换手率→turnover, 成交额→amount | FieldMapper + 昨收计算 | 1h |
| **CapitalFlow** | 资金面 | 板块→需映射, 市值档→需计算, 外盘/内盘→缺失 | FieldMapper + 简化逻辑 | 2h |
| **SectorRotation** | 板块轮动 | 板块→需映射, 市值档→需计算, PE→pe_ttm | FieldMapper + 简化逻辑 | 2h |
| **LimitUpLadder** | 涨停梯队 | 昨收→需计算, 换手率→turnover | FieldMapper + 昨收计算 | 1h |

### 3.3 需额外数据（历史K线/财务/资金流向）

| 模块 | 功能 | 缺失数据 | 数据来源 | 预计工时 |
|:-----|:-----|:---------|:---------|:--------:|
| **TrendEngine** | 均线/MACD/布林带/KDJ | 历史K线(close, high, low, volume) | L1历史K线缓存 / L4 pytdx | 2h |
| **IndexTech** | 指数技术分析 | 历史K线 | L1历史K线缓存 | 1h |
| **RelativeStrength** | 相对强弱 | 历史K线 | L1历史K线缓存 | 1h |
| **VolatilityModule** | 波动率 | 历史K线 | L1历史K线缓存 | 1h |
| **LimitUpLadder** | 连板高度 | 涨停历史DB | L1涨停历史DB | 1h |
| **Valuation** | PE/PB分位 | 历史估值数据 | L1历史日终 | 1h |
| **FinancialQuality** | ROE/现金流 | 完整财务报表 | L4 pytdx | 3h |
| **FundFlowModule** | 资金流向 | 超大单/大单/中单/小单 | L4 pytdx | 2h |
| **OrderBookModule** | 盘口分析 | bid1_volume, ask1_volume | 快照中缺失 | 需采集升级 |
| **ETFAnalysisModule** | ETF分析 | ETF净值 | 快照中缺失 | 需采集升级 |
| **StockScanner** | 个股三维扫描 | 历史K线+资金流向+财务 | 多源聚合 | 4h |

---

## 四、加速架构设计

### 4.1 当前性能瓶颈

| 环节 | 当前方式 | 耗时 | 瓶颈 |
|:-----|:---------|:-----|:-----|
| 快照加载 | `pd.read_parquet()` 单线程 | ~1.5s/5000条 | IO串行 |
| 板块映射 | 逐行遍历+字典查找 | ~0.8s | Python循环 |
| 涨停统计 | 逐行`apply()` | ~0.5s | Python循环 |
| 多模块分析 | 串行执行 | ~3-5s | 无并发 |
| 历史K线加载 | 全量加载 | ~2s | 数据量大 |
| **总计** | — | **~8-12s** | — |

### 4.2 加速方案

#### A. 向量IO加速（pandas向量化）

```python
# 当前（慢）：逐行循环
for _, row in df.iterrows():
    code = row['_raw_code']
    concepts = sector_cache.get(code, [])
    # ...

# 加速（快）：向量化操作
df['concepts'] = df['_raw_code'].map(sector_cache)
df['limit_pct'] = df['_raw_code'].map(limit_pct_map)
df['is_limit_up'] = df['change_pct'] >= df['limit_pct'] - 0.5
```

| 优化项 | 当前 | 优化后 | 加速比 |
|:-------|:-----|:-------|:-------|
| 板块映射 | 逐行字典查找 ~0.8s | `map()` 向量查找 ~0.05s | **16x** |
| 涨停统计 | `apply()` ~0.5s | 布尔索引 ~0.01s | **50x** |
| 市值分层 | `apply()` ~0.3s | `pd.cut()` ~0.02s | **15x** |
| 成本偏离 | `apply()` ~0.3s | 向量计算 ~0.01s | **30x** |

#### B. 多线程并发（ThreadPoolExecutor）

```python
# 模块并行执行
from concurrent.futures import ThreadPoolExecutor

def run_module(module, df, context):
    return module.analyze(df, context)

modules = [macro, sector, abnormal, patterns, gaps, momentum, ...]
with ThreadPoolExecutor(max_workers=4) as executor:
    futures = {executor.submit(run_module, m, df, ctx): m for m in modules}
    results = {m: f.result() for m, f in futures.items()}
```

| 执行方式 | 串行 | 4线程并发 | 加速比 |
|:---------|:-----|:----------|:-------|
| 8个模块 | ~4s | ~1.5s | **2.7x** |

#### C. 缓存池设计（LRU + 预热）

```python
from functools import lru_cache
import pickle

class DataCachePool:
    """多级缓存池"""
    
    def __init__(self):
        self._snapshot_cache = {}      # 快照缓存 {path: df}
        self._sector_cache = None      # 板块映射缓存
        self._history_cache = {}       # 历史K线缓存 {code: df}
        self._limit_up_cache = {}      # 涨停历史缓存 {date: list}
        self._module_result_cache = {} # 模块结果缓存 {key: result}
    
    @lru_cache(maxsize=10)
    def get_snapshot(self, path: str) -> pd.DataFrame:
        """LRU缓存最近10个快照"""
        return pd.read_parquet(path)
    
    @lru_cache(maxsize=1)
    def get_sector_mapping(self) -> Dict:
        """板块映射（日终刷新）"""
        return pd.read_pickle(SECTOR_CACHE_PATH)
    
    @lru_cache(maxsize=100)
    def get_history_kline(self, code: str) -> pd.DataFrame:
        """历史K线LRU缓存（100只）"""
        return load_history_for_code(code)
    
    def get_module_result(self, module_name: str, snapshot_time: int) -> Any:
        """模块结果缓存（15分钟TTL）"""
        key = f"{module_name}_{snapshot_time}"
        return self._module_result_cache.get(key)
    
    def set_module_result(self, module_name: str, snapshot_time: int, result: Any):
        key = f"{module_name}_{snapshot_time}"
        self._module_result_cache[key] = result
```

| 缓存类型 | 命中时节省 | 命中率预估 |
|:---------|:-----------|:-----------|
| 快照缓存 | ~1.5s | 90%（同一快照多次分析） |
| 板块映射缓存 | ~0.5s | 99%（日终刷新） |
| 历史K线缓存 | ~0.5s/股 | 80%（热门股重复分析） |
| 模块结果缓存 | ~0.3s/模块 | 70%（同一快照模块复用） |

#### D. 增量计算（只算变化部分）

```python
class IncrementalAnalyzer:
    """增量分析器 — 只计算变化的部分"""
    
    def __init__(self):
        self._last_df = None
        self._last_results = {}
    
    def analyze(self, df: pd.DataFrame) -> Dict:
        if self._last_df is not None:
            # 找出变化的股票
            changed = df.merge(self._last_df, on='_raw_code', suffixes=('', '_last'))
            changed = changed[
                (changed['price'] != changed['price_last']) |
                (changed['change_pct'] != changed['change_pct_last'])
            ]
            # 只重新计算变化的部分
            if len(changed) < len(df) * 0.3:
                # 增量更新结果
                return self._incremental_update(changed)
        
        # 全量计算
        return self._full_analyze(df)
```

| 场景 | 全量计算 | 增量计算 | 加速比 |
|:-----|:---------|:---------|:-------|
| 15分钟间隔，30%股票变化 | ~5s | ~2s | **2.5x** |
| 5分钟间隔，10%股票变化 | ~5s | ~1s | **5x** |

#### E. 预计算流水线（日终预热）

```python
class PrecomputePipeline:
    """日终预计算流水线"""
    
    def daily_precompute(self, trade_date: str):
        """每日收盘后预计算次日所需数据"""
        # 1. 预加载历史K线到内存
        self._preload_history_klines()
        
        # 2. 预计算板块映射（加速版）
        self._precompute_sector_index()
        
        # 3. 预计算市值分层阈值
        self._precompute_cap_tiers()
        
        # 4. 预计算涨停历史索引
        self._precompute_limit_up_index()
        
        # 5. 预计算估值分位
        self._precompute_valuation_percentiles()
    
    def _preload_history_klines(self):
        """将常用股票K线预加载到内存"""
        history = pd.read_pickle(HISTORY_CACHE_PATH)
        # 只保留最近60日+热门股
        for code, df in history.items():
            if len(df) > 60:
                self._history_cache[code] = df.tail(60)
```

| 预计算项 | 盘中计算耗时 | 日终预计算 | 盘中节省 |
|:---------|:-------------|:-----------|:---------|
| 历史K线加载 | ~2s | 预加载到内存 | ~2s |
| 板块映射构建 | ~0.5s | 预构建字典 | ~0.5s |
| 市值分层 | ~0.3s | 预计算阈值 | ~0.3s |
| 估值分位 | ~1s | 预计算 | ~1s |
| **合计** | **~4s** | **~30s（日终）** | **~4s/次** |

### 4.3 综合加速效果预估

| 优化层 | 优化项 | 单环节加速 | 整体影响 |
|:-------|:-------|:-----------|:---------|
| **向量IO** | 板块映射向量化 | 16x | -0.75s |
| **向量IO** | 涨停统计向量化 | 50x | -0.49s |
| **向量IO** | 市值分层向量化 | 15x | -0.28s |
| **多线程** | 8模块并行 | 2.7x | -2.5s |
| **缓存池** | 快照+板块+K线缓存 | 90%命中 | -2.0s |
| **增量计算** | 只算变化部分 | 2.5x | -3.0s |
| **预计算** | 日终预热 | 100%命中 | -4.0s |
| **总计** | — | — | **~8s → ~1.5s** |

**目标：单次分析 < 2s，支持5分钟级高频分析**

---

## 五、字段映射层设计（FieldMapper）

### 5.1 映射规则

```python
class FieldMapper:
    """字段映射器 — 将快照英文字段映射为模块期望的中文字段"""
    
    # 核心字段映射
    FIELD_MAP = {
        # 基础行情
        'change_pct': '涨跌幅',
        'price': '现价',
        'amount': '成交额(亿)',  # 需要 /1e8 转换
        'turnover': '换手率',
        'volume_ratio': '量比',
        'amplitude': '振幅',
        'high': '最高价',
        'low': '最低价',
        'open': '开盘价',
        'name': '名称',
        '_raw_code': '代码',
        
        # 财务/估值
        'pe_ttm': 'PE(TTM)',
        'pb': 'PB',
        'mkt_cap_total': '流通市值(亿)',  # 需要 /1e8 转换
        
        # 盘口
        'bid1_price': '买一价',
        'ask1_price': '卖一价',
        'avg_price': '均价',
        
        # 需计算的字段
        '昨收': '_computed_',
        '板块': '_sector_mapped_',
        '市值档': '_cap_tier_computed_',
        '外盘': '_missing_',
        '内盘': '_missing_',
        'price_position': '_computed_',
    }
    
    # 转换函数
    TRANSFORMERS = {
        'amount': lambda x: x / 1e8,  # 元 → 亿
        'mkt_cap_total': lambda x: x / 1e8,  # 元 → 亿
    }
    
    @classmethod
    def map_df(cls, df: pd.DataFrame) -> pd.DataFrame:
        """映射DataFrame字段"""
        result = df.copy()
        
        # 1. 直接映射
        for src, dst in cls.FIELD_MAP.items():
            if src in result.columns and dst not in result.columns:
                if dst.startswith('_'):
                    continue  # 跳过需计算的字段
                result[dst] = result[src]
                # 应用转换函数
                if src in cls.TRANSFORMERS:
                    result[dst] = result[dst].apply(cls.TRANSFORMERS[src])
        
        # 2. 计算昨收
        if '昨收' not in result.columns and 'price' in result.columns and 'change_pct' in result.columns:
            result['昨收'] = result['price'] / (1 + result['change_pct'] / 100)
        
        # 3. 计算price_position（收盘位置）
        if 'price_position' not in result.columns:
            if all(c in result.columns for c in ['price', 'low', 'high']):
                result['price_position'] = (result['price'] - result['low']) / (result['high'] - result['low'])
                result['price_position'] = result['price_position'].clip(0, 1)
        
        # 4. 映射板块
        if '板块' not in result.columns:
            sector_cache = cls._load_sector_cache()
            result['板块'] = result['_raw_code'].map(sector_cache)
            result['板块'] = result['板块'].fillna('其他')
        
        # 5. 计算市值档
        if '市值档' not in result.columns and 'mkt_cap_total' in result.columns:
            cap_yi = result['mkt_cap_total'] / 1e8
            result['市值档'] = pd.cut(
                cap_yi,
                bins=[0, 50, 200, 1000, 5000, float('inf')],
                labels=['微盘', '小盘', '中盘', '大盘', '超大盘']
            )
        
        return result
```

### 5.2 映射后可用模块清单

经过FieldMapper映射后，以下模块可直接使用：

| 模块 | 状态变化 | 原因 |
|:-----|:---------|:-----|
| PatternsModule | ❌→✅ | 字段已映射 |
| GapsModule | ❌→✅ | 字段已映射+昨收已计算 |
| IntradayMomentum | ❌→✅ | 字段已映射 |
| BreadthModule | ❌→✅ | 字段已映射+昨收已计算 |
| ChipsModule | ❌→✅ | 字段已映射+昨收已计算 |
| CapitalFlow | ❌→⚠️ | 字段已映射，但外盘/内盘缺失，需简化逻辑 |
| SectorRotation | ❌→⚠️ | 字段已映射，但需简化 |
| LimitUpLadder | ❌→⚠️ | 字段已映射，但连板需历史数据 |
| CapTierModule | ⚠️→✅ | 市值档已计算 |
| CostDeviationModule | ⚠️→✅ | 字段已映射 |

---

## 六、运行方式设计

### 6.1 三种运行模式

```
┌─────────────────────────────────────────────────────────────────┐
│                     IntradayAnalyzer v2.1                        │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  模式A: 单次分析 (CLI)                                           │
│  ─────────────────                                               │
│  $ python intraday_analyzer_v2.py --date 20260821               │
│  → 加载最新快照 → 全量分析 → 输出报告                           │
│  → 耗时: ~2s                                                    │
│                                                                  │
│  模式B: 持续监控 (Daemon)                                        │
│  ─────────────────────                                           │
│  $ python intraday_analyzer_v2.py --watch --interval 15         │
│  → 每15分钟自动采集+分析+输出                                    │
│  → 增量计算，只分析变化部分                                      │
│  → 支持邮件/钉钉/企业微信告警                                    │
│                                                                  │
│  模式C: 实时流式 (Streaming)                                     │
│  ─────────────────────────                                       │
│  $ python intraday_analyzer_v2.py --stream --interval 5       │
│  → 每5分钟高频分析                                               │
│  → 内存缓存池，增量计算                                          │
│  → 只输出变化信号（Delta Report）                                │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### 6.2 数据流架构

```
┌─────────────┐     ┌─────────────┐     ┌─────────────────────────┐
│  快照采集器  │────→│  数据缓存池  │────→│      分析引擎            │
│ (15分钟)    │     │ (LRU+预热)  │     │  ┌─────┐┌─────┐┌─────┐  │
└─────────────┘     └─────────────┘     │  │Macro││Sector││Abnorm│  │
                                         │  └─────┘└─────┘└─────┘  │
┌─────────────┐     ┌─────────────┐     │  ┌─────┐┌─────┐┌─────┐  │
│ 历史K线缓存  │────→│ 字段映射层   │────→│  │Patterns│Gaps│Momentum│  │
│ (日终预热)  │     │ (FieldMapper)│     │  └─────┘└─────┘└─────┘  │
└─────────────┘     └─────────────┘     │  ┌─────┐┌─────┐┌─────┐  │
                                         │  │Breadth│Chips│CapTier│  │
┌─────────────┐     ┌─────────────┐     │  └─────┘└─────┘└─────┘  │
│ 板块映射缓存 │────→│  模块结果缓存 │────→│  ┌─────┐┌─────┐┌─────┐  │
│ (日终预热)  │     │ (15分钟TTL) │     │  │Sentiment│Watchlist│Strategy│  │
└─────────────┘     └─────────────┘     │  └─────┘└─────┘└─────┘  │
                                         └─────────────────────────┘
                                                    │
                                                    ▼
                                         ┌─────────────────────────┐
                                         │      报告生成器          │
                                         │  ┌─────────────────┐    │
                                         │  │ Markdown Report │    │
                                         │  │ HTML Dashboard  │    │
                                         │  │ JSON API        │    │
                                         │  └─────────────────┘    │
                                         └─────────────────────────┘
```

### 6.3 模块调度策略

```python
class ModuleScheduler:
    """模块调度器 — 根据数据可用性动态调度模块"""
    
    MODULE_DEPENDENCIES = {
        'macro': {'deps': [], 'data': ['snapshot']},
        'sector': {'deps': [], 'data': ['snapshot', 'sector_cache']},
        'abnormal': {'deps': [], 'data': ['snapshot']},
        'sentiment': {'deps': ['macro'], 'data': []},
        'patterns': {'deps': [], 'data': ['snapshot']},
        'gaps': {'deps': [], 'data': ['snapshot']},
        'momentum': {'deps': [], 'data': ['snapshot']},
        'breadth': {'deps': [], 'data': ['snapshot']},
        'chips': {'deps': [], 'data': ['snapshot']},
        'cap_tier': {'deps': [], 'data': ['snapshot']},
        'cost_deviation': {'deps': [], 'data': ['snapshot']},
        'trend': {'deps': [], 'data': ['snapshot', 'history_kline']},
        'limit_up_ladder': {'deps': [], 'data': ['snapshot', 'limit_up_history']},
        'fund_flow': {'deps': [], 'data': ['snapshot', 'pytdx']},
        'financial': {'deps': [], 'data': ['snapshot', 'pytdx']},
    }
    
    def schedule(self, available_data: List[str]) -> List[str]:
        """根据可用数据返回可执行的模块列表"""
        executable = []
        for module, info in self.MODULE_DEPENDENCIES.items():
            if all(d in available_data for d in info['data']):
                executable.append(module)
        return executable
    
    def execute_parallel(self, modules: List[str], df: pd.DataFrame, context: Dict) -> Dict:
        """并行执行模块"""
        results = {}
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {}
            for module_name in modules:
                module = self._get_module(module_name)
                future = executor.submit(module.analyze, df, context)
                futures[future] = module_name
            
            for future in as_completed(futures):
                module_name = futures[future]
                try:
                    results[module_name] = future.result()
                except Exception as e:
                    results[module_name] = {'error': str(e)}
        
        return results
```

---

## 七、实施路线图

### Phase 1: 基础修复（1天）

| 任务 | 内容 | 工时 |
|:-----|:-----|:----:|
| 1.1 | 修复 intraday_analyzer_v2.py 语法错误 | 0.5h |
| 1.2 | 实现 FieldMapper 字段映射层 | 2h |
| 1.3 | 验证所有模块在映射后可用 | 2h |
| 1.4 | 修复 AlertDetector 涨停阈值Bug | 1h |

### Phase 2: 加速优化（1天）

| 任务 | 内容 | 工时 |
|:-----|:-----|:----:|
| 2.1 | 向量化优化（板块映射、涨停统计、市值分层） | 3h |
| 2.2 | 实现 DataCachePool（LRU缓存） | 2h |
| 2.3 | 实现多线程并行分析 | 2h |
| 2.4 | 实现增量计算 | 2h |

### Phase 3: 数据扩展（1-2天）

| 任务 | 内容 | 工时 |
|:-----|:-----|:----:|
| 3.1 | 接入历史K线缓存，激活 TrendEngine | 3h |
| 3.2 | 接入涨停历史DB，激活 LimitUpLadder | 2h |
| 3.3 | 接入估值历史，激活 Valuation | 2h |
| 3.4 | 接入 pytdx，激活 FinancialQuality/FundFlow | 4h |

### Phase 4: 运行方式（1天）

| 任务 | 内容 | 工时 |
|:-----|:-----|:----:|
| 4.1 | 实现持续监控模式（--watch） | 3h |
| 4.2 | 实现实时流式模式（--stream） | 3h |
| 4.3 | 实现日终预计算流水线 | 2h |
| 4.4 | 集成告警通知（钉钉/企业微信） | 2h |

---

## 八、关键结论

1. **数据不是问题**：L1本地数据已覆盖90%分析需求，问题在于**字段名不匹配**
2. **FieldMapper是钥匙**：建立字段映射层后，20+模块中**15个可直接激活**
3. **加速空间巨大**：向量IO+多线程+缓存+增量，可将分析时间从**8s降至1.5s**
4. **分层激活策略**：
   - **立即可用**（10个模块）：Macro, Sector, Abnormal, Sentiment, Watchlist, Strategy, Alert, DynamicSector, CapTier, CostDeviation
   - **映射后可用**（5个模块）：Patterns, Gaps, Momentum, Breadth, Chips
   - **需历史数据**（5个模块）：Trend, LimitUpLadder, Valuation, RelativeStrength, Volatility
   - **需pytdx**（4个模块）：FinancialQuality, FundFlow, StockScanner, IndexTech
   - **需采集升级**（2个模块）：OrderBook, ETFAnalysis
