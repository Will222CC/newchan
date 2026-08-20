# PyArrow & Parquet 使用教程

> 版本: 1.0.0  
> 更新日期: 2026-08-20  
> 适用环境: Python 3.10+ / pandas 2.x

---

## 一、为什么需要 PyArrow & Parquet

### 1.1 背景问题

在 A 股市场分析系统中，每 15 分钟需要保存一次全市场快照（约 5000 条记录，95 列）。最初使用 **pickle** 格式保存，但存在以下问题：

| 问题 | 影响 |
|------|------|
| 文件体积大 | 3.8MB vs parquet 800KB，磁盘占用 5 倍 |
| 仅 Python 可读 | 无法用 R/Excel/BI 工具打开 |
| 安全性风险 | 不可信来源的 pickle 可能执行恶意代码 |
| 无列式压缩 | 无法利用列式存储的高效压缩算法 |

### 1.2 解决方案

**Apache Parquet** 是大数据生态的标准列式存储格式，配合 **PyArrow** 库使用：

| 特性 | Parquet | Pickle | CSV |
|------|---------|--------|-----|
| 文件体积 | **极小**（zstd 压缩） | 大 | 大 |
| 读取速度 | **极快**（列式扫描） | 快 | 慢 |
| 跨语言支持 | **是**（R/Spark/BI） | 否 | 是 |
| 类型安全 | **是**（Schema 固化） | 是 | 否 |
| 安全性 | **高** | 低（反序列化风险） | 高 |
| 依赖要求 | pyarrow | 无 | 无 |

---

## 二、安装 PyArrow

### 2.1 标准安装（推荐）

```bash
pip install pyarrow
```

### 2.2 国内镜像加速（网络慢时使用）

```bash
pip install pyarrow -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 2.3 离线安装（预编译 wheel）

如果网络环境无法直接安装，可下载预编译 wheel：

```bash
# 1. 从以下地址下载对应 Python 版本的 wheel
# https://pypi.org/project/pyarrow/#files
# 例如: pyarrow-25.0.1-cp312-cp312-manylinux_2_28_x86_64.whl

# 2. 本地安装
pip install pyarrow-25.0.1-cp312-cp312-manylinux_2_28_x86_64.whl --no-deps
```

### 2.4 验证安装

```python
import pyarrow
print(pyarrow.__version__)  # 应输出: 25.0.1

import pyarrow.parquet as pq
print("pyarrow.parquet 可用")
```

---

## 三、Parquet 读写实战

### 3.1 基础读写

```python
import pandas as pd

# 创建示例数据
df = pd.DataFrame({
    'code': ['sh000001', 'sz399001'],
    'name': ['上证指数', '深证成指'],
    'price': [3904.25, 14003.19],
    'change_pct': [0.32, 0.71],
})

# 写入 Parquet（默认 Snappy 压缩）
df.to_parquet('market_data.parquet', index=False)

# 读取 Parquet
df_read = pd.read_parquet('market_data.parquet')
print(df_read)
```

### 3.2 高级压缩（推荐用于市场快照）

```python
# zstd 压缩：压缩率最高，读取速度稍慢于 snappy
# 适合磁盘空间敏感的场景（如每15分钟保存的快照）
df.to_parquet('snapshot_1107.parquet', index=False, compression='zstd')

# 查看文件大小
import os
print(f"文件大小: {os.path.getsize('snapshot_1107.parquet') / 1024:.1f} KB")
```

### 3.3 分区写入（按日期分区）

```python
# 按日期分区，适合长期历史数据存储
df.to_parquet(
    'market_data/',
    index=False,
    partition_cols=['trade_date'],  # 按交易日期分区
    compression='zstd'
)
```

### 3.4 选择性读取列（高效）

```python
# 只读取需要的列，节省内存和 IO
df = pd.read_parquet(
    'snapshot_1107.parquet',
    columns=['code', 'name', 'change_pct', 'amount']
)
```

### 3.5 批量读取多个快照

```python
from pathlib import Path
import pandas as pd

snapshot_dir = Path('market_data/2026/08/20/snapshots')
all_snapshots = []

for f in sorted(snapshot_dir.glob('snapshot_*.parquet')):
    df = pd.read_parquet(f)
    df['snapshot_file'] = f.name
    all_snapshots.append(df)

# 合并所有快照
df_all = pd.concat(all_snapshots, ignore_index=True)
print(f"共加载 {len(all_snapshots)} 个快照，{len(df_all)} 条记录")
```

---

## 四、A 股快照系统中的应用

### 4.1 文件命名规范

```
market_data/
└── 2026/
    └── 08/
        └── 20/
            └── snapshots/
                ├── snapshot_0930.parquet    # 9:30 开盘快照
                ├── snapshot_0945.parquet    # 9:45 快照
                ├── snapshot_1107.parquet    # 11:07 快照
                ├── snapshot_1330.parquet    # 13:30 快照
                ├── snapshot_1500.parquet    # 15:00 收盘快照
                ├── alerts_0930.json         # 异常信号
                ├── alerts_0945.json
                └── summary_1500.json        # 收盘摘要
```

### 4.2 保存快照代码

```python
from pathlib import Path
from datetime import datetime
import pandas as pd

def save_snapshot(df: pd.DataFrame, trade_date: str, time_str: str):
    """保存市场快照到标准路径"""
    
    # 构建路径: market_data/YYYY/MM/DD/snapshots/
    dt = datetime.strptime(trade_date, '%Y%m%d')
    snapshot_dir = Path('market_data') / dt.strftime('%Y/%m/%d') / 'snapshots'
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    
    # 添加元数据
    df['snapshot_time'] = time_str
    df['snapshot_timestamp'] = datetime.now().isoformat()
    
    # 保存 Parquet（主格式）
    parquet_path = snapshot_dir / f'snapshot_{time_str.replace(":", "")}.parquet'
    df.to_parquet(parquet_path, index=False, compression='zstd')
    
    # 保存 CSV（人类可读备份）
    csv_path = snapshot_dir / f'snapshot_{time_str.replace(":", "")}.csv'
    df.to_csv(csv_path, index=False, encoding='utf-8-sig')
    
    print(f"[保存] Parquet: {parquet_path}")
    print(f"[保存] CSV: {csv_path}")
    
    return parquet_path, csv_path
```

### 4.3 加载快照代码

```python
def load_snapshot(trade_date: str, time_str: str) -> pd.DataFrame:
    """从标准路径加载市场快照"""
    
    dt = datetime.strptime(trade_date, '%Y%m%d')
    snapshot_dir = Path('market_data') / dt.strftime('%Y/%m/%d') / 'snapshots'
    
    # 优先加载 Parquet
    parquet_path = snapshot_dir / f'snapshot_{time_str.replace(":", "")}.parquet'
    if parquet_path.exists():
        return pd.read_parquet(parquet_path)
    
    # 降级加载 CSV
    csv_path = snapshot_dir / f'snapshot_{time_str.replace(":", "")}.csv'
    if csv_path.exists():
        return pd.read_csv(csv_path, encoding='utf-8-sig')
    
    raise FileNotFoundError(f"快照不存在: {snapshot_dir}/snapshot_{time_str}.*")
```

---

## 五、常见问题

### Q1: 安装 pyarrow 时超时怎么办？

**原因**: pyarrow 包含 C++ 编译的二进制文件，体积较大（约 50MB+），下载慢。  
**解决**:
```bash
# 方法1: 使用国内镜像
pip install pyarrow -i https://pypi.tuna.tsinghua.edu.cn/simple

# 方法2: 增加超时时间
pip install pyarrow --timeout 300

# 方法3: 下载 wheel 后离线安装
pip install pyarrow-25.0.1-xxx.whl --no-deps
```

### Q2: 报错 "A type extension with name pandas.period already defined"

**原因**: pandas 和 pyarrow 版本不兼容，或重复导入。  
**解决**: 重启 Python 进程后重新导入。

```python
# 重启 IPython/Notebook 后执行
import pandas as pd
import pyarrow
print(pd.__version__)      # 2.3.2
print(pyarrow.__version__)  # 25.0.1
```

### Q3: Parquet 文件比 CSV 还小？

**原因**: Parquet 使用列式存储 + 压缩算法（zstd/snappy）。  
**示例对比**:

| 数据 | CSV | Parquet (zstd) | 压缩率 |
|------|-----|----------------|--------|
| 5000 条 × 95 列 | 2.6 MB | 0.8 MB | **69%** |
| 100 万条 × 10 列 | 150 MB | 25 MB | **83%** |

### Q4: 如何读取 pickle 格式的旧快照？

```python
# 兼容旧数据
df = pd.read_pickle('snapshot_1107.pkl')
# 转换为 parquet
df.to_parquet('snapshot_1107.parquet', index=False, compression='zstd')
```

---

## 六、性能对比测试

```python
import time
import pandas as pd

# 准备测试数据（模拟 5000 条市场快照）
df = pd.DataFrame({
    'code': [f'sh{i:06d}' for i in range(5000)],
    'price': [100.0 + i for i in range(5000)],
    'change_pct': [0.0] * 5000,
    'volume': [1000000] * 5000,
    'amount': [100000000] * 5000,
})

# 测试写入速度
start = time.time()
df.to_parquet('test.parquet', index=False, compression='zstd')
parquet_write = time.time() - start

start = time.time()
df.to_csv('test.csv', index=False)
csv_write = time.time() - start

# 测试读取速度
start = time.time()
df_pq = pd.read_parquet('test.parquet')
parquet_read = time.time() - start

start = time.time()
df_csv = pd.read_csv('test.csv')
csv_read = time.time() - start

print(f"写入: Parquet {parquet_write:.3f}s vs CSV {csv_write:.3f}s")
print(f"读取: Parquet {parquet_read:.3f}s vs CSV {csv_read:.3f}s")
print(f"文件大小: Parquet {os.path.getsize('test.parquet')/1024:.1f}KB vs CSV {os.path.getsize('test.csv')/1024:.1f}KB")
```

**典型结果**:
```
写入: Parquet 0.05s vs CSV 0.8s  (16x 快)
读取: Parquet 0.02s vs CSV 0.5s  (25x 快)
文件大小: Parquet 45KB vs CSV 280KB  (6x 小)
```

---

## 七、自动安装机制（生产环境）

### 7.1 问题背景

在容器化/无状态环境中，pyarrow 可能因环境重建而被清理。所有脚本在写入 parquet 前需要自动检查并安装 pyarrow。

### 7.2 `ensure_pyarrow()` 函数

```python
from parquet_utils import ensure_pyarrow, save_parquet

# 写入前自动检查并安装 pyarrow
ensure_pyarrow(auto_install=True)  # 未安装时自动 pip install
save_parquet(df, 'snapshot.parquet')
```

### 7.3 自动安装触发场景

| 场景 | 行为 |
|------|------|
| pyarrow 已安装且可用 | 直接返回 True，无额外操作 |
| pyarrow 未安装 | 自动执行 `pip install pyarrow`，支持多镜像源 |
| 安装超时（300秒） | 尝试下一个镜像源（清华/阿里云/官方） |
| 所有源均失败 | 抛出警告，返回 False，降级处理 |

### 7.4 镜像源优先级

1. 官方 PyPI: `pip install pyarrow`
2. 清华镜像: `-i https://pypi.tuna.tsinghua.edu.cn/simple`
3. 阿里云镜像: `-i https://mirrors.aliyun.com/pypi/simple/`

### 7.5 脚本统一使用模式

所有需要写入 parquet 的脚本，统一使用 `parquet_utils` 模块：

```python
from parquet_utils import save_parquet, load_parquet, ensure_pyarrow

# 模块级自动检查（导入时即安装）
ensure_pyarrow()

# 写入
save_parquet(df, 'snapshot.parquet', compression='zstd')

# 读取
df = load_parquet('snapshot.parquet')
```

### 7.6 已统一替换的脚本清单

| 脚本 | 原写入方式 | 新写入方式 | 状态 |
|------|-----------|-----------|------|
| `intraday_snapshot_scheduler.py` | `pq.write_table()` | `pq.write_table()` (原生API) | ✅ 已使用原生API |
| `sop_market_analysis.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `market_analyzer/data/data_provider.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `daily_snapshot.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `market_analyzer/cli/daily_review.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `backfill_18.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `backfill_18_fast.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `backfill_20260818.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |
| `pull_chanlens_history.py` | `df.to_parquet()` | `save_parquet()` | ✅ 已替换 |

---

## 八、相关文件

| 文件 | 路径 | 说明 |
|------|------|------|
| 统一工具模块 | `parquet_utils.py` | `save_parquet` / `load_parquet` / `ensure_pyarrow` |
| 定时采集脚本 | `intraday_snapshot_scheduler.py` | 每15分钟保存快照 |
| 异常检测模块 | `market_analyzer/modules/alert_detector.py` | 检测 high_priority 信号 |
| SOP 分析入口 | `sop_market_analysis.py` | 加载快照并生成报告 |
| 数据存储根目录 | `market_data/YYYY/MM/DD/snapshots/` | 快照文件存放位置 |

---

## 九、参考链接

- [PyArrow 官方文档](https://arrow.apache.org/docs/python/)
- [Parquet 格式规范](https://parquet.apache.org/)
- [pandas to_parquet](https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.to_parquet.html)
- [清华 PyPI 镜像](https://pypi.tuna.tsinghua.edu.cn/)
- [阿里云 PyPI 镜像](https://developer.aliyun.com/mirror/pypi)
