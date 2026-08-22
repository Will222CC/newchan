# IntradayAnalyzer v2.0 PRD — 盘中快照复盘分析系统

## 一、问题诊断

### 1.1 当前脚本(v1.0)输出 vs 期望输出差异

| 维度 | v1.0脚本输出 | 期望输出(v2.0框架) | 差距 |
|:-----|:------------|:-------------------|:-----|
| **涨停统计** | 统一≥9.9%，未区分市场 | 主板≥9.5%/创业板科创板≥19.5%/北交所≥29.5% | **严重** |
| **跌停统计** | 统一≤-9.9% | 同上，按市场类型区分 | **严重** |
| **炸板判断** | 5-9.9% + 换手>5% | 按市场类型：主板5-9.5%/20cm 10-19.5%/30cm 15-29.5% | **严重** |
| **天地板判断** | 振幅≥18% | 主板≥18%/20cm≥35%/30cm≥55% | 中 |
| **观察清单** | ❌ 无 | 10只个股，含缠论结构/评分/支撑压力 | **严重** |
| **多时间点对比** | 仅最近2个快照 | 支持N个时间点趋势对比 | 中 |
| **昨日对比** | ❌ 无 | 与昨日收盘数据对比 | 中 |
| **情绪评分** | ❌ 无 | 0-10分量化评分 | 中 |
| **三情景推演** | 简单趋势预判 | 乐观/中性/悲观三情景+仓位建议 | 中 |
| **缠论标注** | ❌ 无 | 中枢[ZG,ZD]/背驰段/三买三卖标准记号 | **严重** |
| **板块增量** | 仅当前表现 | 时间段增量对比+方向判断 | 中 |
| **报告格式** | 简单Markdown | 专业术语+条件动作+标准表格 | 中 |

### 1.2 核心Bug：涨跌幅阈值硬编码

```python
# v1.0 错误代码 (MacroEngine.analyze)
'limit_up': int((s >= 9.9).sum()),      # ❌ 主板/创业板/科创板/北交所统一阈值
'limit_down': int((s <= -9.9).sum()),   # ❌ 同上

# v1.0 错误代码 (AbnormalDetector.detect)
zhaban = df_stock[(df_stock['change_pct'] >= 5) & (df_stock['change_pct'] < 9.9) &
                  (df_stock['turnover'] > 5)]  # ❌ 20cm市场正常波动被误报为炸板

dtb = df_stock[df_stock['amplitude'] >= 18]  # ❌ 20cm市场振幅18%只是正常波动
```

**影响**：
- 创业板/科创板20cm涨停被漏报或误报
- 20cm市场正常波动(5-19%)被误报为"炸板"
- 20cm市场振幅18-35%被误报为"天地板"
- 情绪统计数据严重失真

---

## 二、改进目标

### 2.1 核心目标
1. **修复阈值Bug**：按市场类型动态计算涨跌停/炸板/天地板阈值
2. **新增观察清单**：10只个股，含缠论结构/趋势评分/财务评分/支撑压力
3. **多时间点分析**：支持N个快照对比+昨日收盘对比
4. **升级报告格式**：符合v2.0框架（专业术语+缠论术语+条件动作）

### 2.2 性能目标
- 单快照分析 < 5s（当前~2s，新增模块后目标<5s）
- 支持最多10个快照同时对比
- 内存占用 < 2GB

---

## 三、详细设计

### 3.1 市场类型识别模块 (MarketClassifier)

```python
class MarketClassifier:
    """市场类型识别器 — 根据股票代码识别所属市场及涨跌幅限制"""
    
    MARKET_RULES = {
        'sh688':  {'name': '科创板', 'limit': 20.0, 'prefix': 'sh688'},
        'sz300':  {'name': '创业板', 'limit': 20.0, 'prefix': 'sz300'},
        'bj':     {'name': '北交所', 'limit': 30.0, 'prefix': 'bj'},
        'st':     {'name': 'ST股',   'limit': 5.0,  'pattern': r'\*?ST'},
        'sh':     {'name': '沪市主板', 'limit': 10.0, 'prefix': 'sh'},
        'sz':     {'name': '深市主板', 'limit': 10.0, 'prefix': 'sz'},
    }
    
    @classmethod
    def classify(cls, code: str, name: str = '') -> Dict:
        """返回: {'market': str, 'limit_pct': float, 'is_st': bool}"""
        
    @classmethod
    def get_limit_threshold(cls, code: str, name: str = '') -> float:
        """返回涨停阈值(如: 9.5, 19.5, 29.5, 4.5)"""
        
    @classmethod
    def is_limit_up(cls, change_pct: float, code: str, name: str = '') -> bool:
        """判断是否涨停"""
        
    @classmethod
    def is_limit_down(cls, change_pct: float, code: str, name: str = '') -> bool:
        """判断是否跌停"""
```

**阈值规则**：

| 市场类型 | 代码前缀 | 涨跌幅限制 | 涨停阈值 | 跌停阈值 | 炸板区间 | 天地板阈值 |
|:---------|:---------|:----------:|:--------:|:--------:|:---------|:----------|
| 沪市主板 | sh (非688) | ±10% | ≥9.5% | ≤-9.5% | 5-9.5% | ≥18% |
| 深市主板 | sz (非300) | ±10% | ≥9.5% | ≤-9.5% | 5-9.5% | ≥18% |
| 科创板 | sh688 | ±20% | ≥19.5% | ≤-19.5% | 10-19.5% | ≥35% |
| 创业板 | sz300 | ±20% | ≥19.5% | ≤-19.5% | 10-19.5% | ≥35% |
| 北交所 | bj | ±30% | ≥29.5% | ≤-29.5% | 15-29.5% | ≥55% |
| ST股 | 任意 | ±5% | ≥4.5% | ≤-4.5% | 3-4.5% | ≥9% |

### 3.2 修复后的MacroEngine

```python
class MacroEngine:
    def analyze(self, data: Dict) -> Dict:
        # ... 原有代码 ...
        
        # 按市场类型分类统计涨停跌停
        df_stock = data.get('df_stock')
        limit_up_counts = {}
        limit_down_counts = {}
        
        for _, row in df_stock.iterrows():
            code = row['_raw_code']
            name = row['name']
            cp = row['change_pct']
            market = MarketClassifier.classify(code, name)
            mtype = market['market']
            
            if MarketClassifier.is_limit_up(cp, code, name):
                limit_up_counts[mtype] = limit_up_counts.get(mtype, 0) + 1
            if MarketClassifier.is_limit_down(cp, code, name):
                limit_down_counts[mtype] = limit_down_counts.get(mtype, 0) + 1
        
        sentiment = {
            # ... 原有字段 ...
            'limit_up': sum(limit_up_counts.values()),
            'limit_down': sum(limit_down_counts.values()),
            'limit_up_by_market': limit_up_counts,
            'limit_down_by_market': limit_down_counts,
        }
```

### 3.3 修复后的AbnormalDetector

```python
class AbnormalDetector:
    def detect(self, data: Dict) -> Dict:
        df_stock = data.get('df_stock')
        
        # 炸板：按市场类型判断
        zhaban_records = []
        for _, row in df_stock.iterrows():
            code = row['_raw_code']
            name = row['name']
            cp = row['change_pct']
            to = row['turnover']
            market = MarketClassifier.classify(code, name)
            limit = market['limit_pct']
            
            # 炸板 = 涨幅在( limit*0.5 , limit-0.5 )区间 + 高换手
            if limit * 0.5 <= cp < limit - 0.5 and to > 5:
                zhaban_records.append({...})
        
        # 天地板：按市场类型判断
        dtb_records = []
        for _, row in df_stock.iterrows():
            code = row['_raw_code']
            name = row['name']
            amp = row['amplitude']
            market = MarketClassifier.classify(code, name)
            limit = market['limit_pct']
            
            # 天地板阈值 = limit * 1.8
            if amp >= limit * 1.8:
                dtb_records.append({...})
```

### 3.4 新增模块：观察清单生成器 (WatchlistGenerator)

```python
class WatchlistGenerator:
    """观察清单生成器 — 从多维度候选池筛选10只优质标的"""
    
    CANDIDATE_POOLS = ['continuous', 'reversal', 'surge', 'volume', 'breakout']
    
    def generate(self, data: Dict, prev_data: Dict = None, 
                 yest_data: Dict = None, n: int = 10) -> List[Dict]:
        """
        候选池：
        1. 连续强势：昨日涨 + 今日涨，未涨停
        2. 反转强势：昨日跌 + 今日大涨(>5%)，未涨停
        3. 快速拉升：时间段内涨幅变化最大
        4. 放量突破：量比>5 + 涨>3% + 未涨停
        5. 突破新高：创N日新高 + 放量
        
        评分维度：
        - 趋势评分(0-10)：涨幅 + 量比 + 换手率
        - 财务评分(0-10)：PE/PB粗略推断
        - 缠论结构：基于涨跌幅/振幅/位置推断
        - 关键支撑/压力：基于今日高低点
        
        排除：指数/ETF/ST/已涨停
        """
```

**观察清单字段**：

| 字段 | 类型 | 说明 |
|:-----|:-----|:-----|
| name | str | 股票名称 |
| code | str | 股票代码 |
| change_pct | float | 当前涨跌幅 |
| price | float | 当前价格 |
| chan_structure | str | 缠论结构位置描述 |
| trend_score | float | 趋势评分(0-10) |
| finance_score | float | 财务评分(0-10) |
| support | float | 关键支撑位 |
| pressure | float | 关键压力位 |
| concepts | str | 所属概念(前2个) |
| trigger_condition | str | 触发条件(如果...则...) |
| stop_loss | str | 止损条件 |
| pool_source | str | 来源候选池 |

### 3.5 新增模块：多时间点对比引擎 (MultiTimeframeEngine)

```python
class MultiTimeframeEngine:
    """多时间点对比引擎 — 支持N个快照对比+昨日收盘对比"""
    
    def compare_indices(self, snapshots: List[Dict]) -> List[Dict]:
        """对比核心指数在多个时间点的表现"""
        
    def compare_sentiment(self, snapshots: List[Dict]) -> Dict:
        """对比市场情绪在多个时间点的变化"""
        
    def compare_sectors(self, snapshots: List[Dict]) -> Dict:
        """对比板块在多个时间点的增量变化"""
        
    def compare_stocks(self, snapshots: List[Dict]) -> Dict:
        """对比个股在多个时间点的增量变化"""
```

### 3.6 新增模块：情绪评分引擎 (SentimentScorer)

```python
class SentimentScorer:
    """情绪评分引擎 — 0-10分量化市场情绪"""
    
    def calculate(self, macro: Dict, sector: Dict, abnormal: Dict) -> float:
        """
        评分公式：
        base = 5.0
        + avg_change * 2.0           # 平均涨跌影响
        + (up_ratio - 50) * 0.1       # 上涨率影响
        + limit_up * 0.05             # 涨停家数加分
        - limit_down * 0.1            # 跌停家数减分
        - (down_5pct - up_5pct) * 0.02  # 大跌家数减分
        
        区间映射：
        0-2: 极度恐慌 | 2-4: 偏空 | 4-6: 中性
        6-8: 偏强 | 8-10: 极度乐观
        """
```

### 3.7 新增模块：策略生成器 (StrategyGenerator)

```python
class StrategyGenerator:
    """策略生成器 — 生成明日投资策略"""
    
    def generate(self, macro: Dict, sector: Dict, sentiment: float, 
                 watchlist: List[Dict]) -> Dict:
        """
        输出：
        {
            'market_forecast': {
                'support': {...},      # 关键支撑位
                'pressure': {...},     # 关键压力位
                'scenarios': [         # 三情景推演
                    {'name': '乐观', 'condition': '...', 'probability': 0.25, 'position': '6-7成'},
                    {'name': '中性', 'condition': '...', 'probability': 0.50, 'position': '4-5成'},
                    {'name': '悲观', 'condition': '...', 'probability': 0.25, 'position': '2-3成'},
                ]
            },
            'sector_allocation': {
                'attack': [...],       # 主攻板块
                'defense': [...],      # 防御板块
                'avoid': [...],        # 回避板块
            },
            'position_discipline': {
                'total_range': '3-5成',
                'open_condition': '...',
                'stop_loss': '...',
            },
            'watchlist': [...],        # 观察清单
        }
        """
```

### 3.8 报告生成器升级 (ReportGenerator)

```python
class ReportGenerator:
    """报告生成器 v2.0 — 符合v2.0框架的输出格式"""
    
    def generate(self, results: Dict) -> str:
        """
        输出结构：
        1. 市场概览（指数+情绪+涨跌分布）
        2. 板块分析（当前表现+增量对比）
        3. 关键信号（3个+背离点）
        4. 个股扫描（拉升/跳水/涨停/跌停）
        5. 明日投资策略（大盘预判+板块配置+仓位纪律+观察清单）
        6. 异常信号汇总
        
        格式要求：
        - 专业术语：标准金融术语 + 缠论术语
        - 数据表格：关键数据用Markdown表格
        - 条件→动作：策略使用"如果...则..."格式
        - 缠论标注：中枢[ZG,ZD]、背驰段、三买/三卖
        - 字数控制：1500-2500字
        """
```

---

## 四、数据流

```
用户触发复盘
    ↓
加载N个快照文件 (snapshot_*.parquet)
    ↓
市场类型识别 (MarketClassifier) — 为每只股票标注市场类型
    ↓
四层数据获取 (IntradayDataLoader)
    ↓
宏观情绪引擎 (MacroEngine) — 修复阈值Bug
    ↓
板块雷达 (SectorRadar)
    ↓
异动探测器 (AbnormalDetector) — 修复阈值Bug
    ↓
多时间点对比引擎 (MultiTimeframeEngine) — 新增
    ↓
情绪评分引擎 (SentimentScorer) — 新增
    ↓
观察清单生成器 (WatchlistGenerator) — 新增
    ↓
策略生成器 (StrategyGenerator) — 新增
    ↓
报告生成器 (ReportGenerator) — 升级格式
    ↓
输出结构化复盘报告 (Markdown)
```

---

## 五、异常处理

| 异常场景 | 处理方案 |
|:---------|:---------|
| 快照文件损坏 | 跳过该快照，使用可用快照分析，注明置信度 |
| 昨日数据缺失 | 跳过昨日对比，仅做当日分析 |
| 板块映射缓存缺失 | 基于股票名称关键词匹配，注明数据来源 |
| easy_tdx不可用 | 技术指标模块降级，仅输出基础数据 |
| 非交易日 | 输出最近一个交易日复盘 |
| 缠论结构模糊 | 标注"结构待确认"，不强行解读 |

---

## 六、版本规划

| 版本 | 功能 | 优先级 | 预计工时 |
|:-----|:-----|:------:|:--------:|
| v2.0 | 修复阈值Bug + 市场类型识别 | P0 | 2h |
| v2.1 | 新增观察清单生成器 | P0 | 2h |
| v2.2 | 新增多时间点对比引擎 | P1 | 2h |
| v2.3 | 新增情绪评分+策略生成器 | P1 | 2h |
| v2.4 | 升级报告格式 | P1 | 2h |
