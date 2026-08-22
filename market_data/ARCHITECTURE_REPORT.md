
# 市场数据架构 v2.1 - 完成报告
# 生成时间: 2026-08-20
# ===========================================

## 一、三层缓存架构

| 层级 | 存储介质 | 查询延迟 | 适用场景 |
|------|---------|---------|---------|
| L1 内存 | Python Dict | 0.001-0.1 ms | 个股查板块、板块查成分、实时筛选 |
| L2 Parquet | 列式文件 | 5-50 ms | 批量分析、向量化计算、热力图生成 |
| L3 SQLite | 关系型DB | 1-10 s | 复杂JOIN、历史回溯、精确统计 |

## 二、数据表结构

### 2.1 板块数据 (已填充)
- block_info: 547 条 (概念269 + 风格161 + 指数117)
- block_members: 73,468 条 (板块-成分股映射)

### 2.2 股票数据 (已填充)
- stock_list: 831 条 (含指数、A股、B股)

### 2.3 待填充表
- block_daily: 板块每日行情 (需接入实时数据源)
- stock_finance: 财务基线 (需接入财报数据)
- stock_xdxr: 除权除息 (需接入事件数据)

## 三、性能基准

### 3.1 L1 内存缓存
- 单股查板块: 0.06 ms
- 单股查概念: 0.06 ms  
- 板块查成分(400只): 0.09 ms
- 批量1000只: 1.66 ms (0.0017 ms/只)

### 3.2 L2 Parquet
- 加载全量概念板块: 6.5 ms
- 加载板块成分股: 23.7 ms

### 3.3 L3 SQLite
- 板块交叉分析: 6.3 s (复杂JOIN)

## 四、核心发现

1. 概念板块重叠度高：人工智能与 DeepSeek 重叠 46.8%
2. 个股概念集中度：最高 47 个概念板块（000988, 002236）
3. 板块规模差异大：最大400只(一带一路)，最小11只(风沙治理)

## 五、文件清单

- /mnt/agents/output/market_analyzer/data/meta_manager.py (元数据管理器)
- /mnt/agents/output/market_data/market_tracker_v2.db (SQLite数据库)
- /mnt/agents/output/market_data/parquet/block_info_20260820.parquet
- /mnt/agents/output/market_data/parquet/block_members_20260820.parquet
- /mnt/agents/output/market_data/parquet/stock_list_20260820.parquet
