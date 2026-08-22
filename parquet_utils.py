# -*- coding: utf-8 -*-
"""Parquet 工具模块 - 解决 pandas/pyarrow 兼容性问题

版本: 1.0.0
问题背景:
    pandas 2.3.2 + pyarrow 25.0.1 组合下，df.to_parquet() 可能因
    pandas 内部扩展类型重复注册导致写入失败（0字节文件）。
    
    错误: ArrowKeyError: A type extension with name pandas.period already defined

解决方案:
    统一使用 pyarrow 原生 API 写入，pandas API 读取。
    
    写入: pa.Table.from_pandas(df) + pq.write_table(table, path)
    读取: pd.read_parquet(path) [正常]

使用方法:
    from parquet_utils import save_parquet, load_parquet
    
    # 写入
    save_parquet(df, 'snapshot.parquet', compression='zstd')
    
    # 读取
    df = load_parquet('snapshot.parquet')
    
    # 批量写入多个 DataFrame
    write_multiple({'snapshot_1': df1, 'snapshot_2': df2}, 'output_dir/')
"""

import os
import sys
import subprocess
import warnings
from pathlib import Path
from typing import Union, Optional, Dict, List

import pandas as pd


# =============================================================================
# PyArrow 自动安装/检查
# =============================================================================

def ensure_pyarrow(auto_install: bool = True, timeout: int = 300) -> bool:
    """
    检查 pyarrow 是否已安装，如未安装则自动安装
    
    Args:
        auto_install: 未安装时是否自动安装
        timeout: 安装超时时间（秒）
        
    Returns:
        bool: True 表示 pyarrow 可用
    """
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
        # 验证版本兼容性
        import pandas as pd
        pa_version = pa.__version__
        pd_version = pd.__version__
        # 简单功能测试
        _test = pa.array([1, 2, 3])
        return True
    except ImportError:
        if not auto_install:
            warnings.warn("pyarrow 未安装，且 auto_install=False，跳过安装")
            return False
        
        print("[ensure_pyarrow] pyarrow 未安装，开始自动安装...")
        
        # 尝试多个镜像源
        mirrors = [
            ["pip", "install", "pyarrow", "-q"],
            ["pip", "install", "pyarrow", "-q", "-i", "https://pypi.tuna.tsinghua.edu.cn/simple", "--trusted-host", "pypi.tuna.tsinghua.edu.cn"],
            ["pip", "install", "pyarrow", "-q", "-i", "https://mirrors.aliyun.com/pypi/simple/", "--trusted-host", "mirrors.aliyun.com"],
        ]
        
        for i, cmd in enumerate(mirrors):
            try:
                print(f"[ensure_pyarrow] 尝试安装源 {i+1}/{len(mirrors)}...")
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout
                )
                if result.returncode == 0:
                    # 重新导入验证
                    import importlib
                    import pyarrow
                    import pyarrow.parquet as pq
                    importlib.reload(pyarrow)
                    print(f"[ensure_pyarrow] ✅ 安装成功: pyarrow {pyarrow.__version__}")
                    return True
            except subprocess.TimeoutExpired:
                print(f"[ensure_pyarrow] 安装源 {i+1} 超时")
            except Exception as e:
                print(f"[ensure_pyarrow] 安装源 {i+1} 失败: {e}")
        
        warnings.warn("[ensure_pyarrow] ❌ 所有安装源均失败，pyarrow 不可用")
        return False


def _get_pyarrow():
    """获取 pyarrow 模块（确保已安装）"""
    ensure_pyarrow()
    import pyarrow as pa
    import pyarrow.parquet as pq
    return pa, pq


# =============================================================================
# 核心写入函数
# =============================================================================

def save_parquet(
    df: pd.DataFrame,
    path: Union[str, Path],
    compression: str = "zstd",
    index: bool = False,
    preserve_str_cols: Optional[List[str]] = None,
    **kwargs
) -> Path:
    """
    安全写入 Parquet（绕过 pandas to_parquet 兼容性问题）
    
    Args:
        df: 要保存的 DataFrame
        path: 文件路径
        compression: 压缩算法 ('zstd', 'snappy', 'gzip', 'brotli', 'lz4', 'none')
        index: 是否保存索引
        preserve_str_cols: 强制保留为字符串的列名列表
        **kwargs: 传递给 pq.write_table 的额外参数
        
    Returns:
        Path: 保存后的文件路径
        
    Raises:
        ValueError: df 为空或 path 无效
        IOError: 写入失败
    """
    if df is None or df.empty:
        raise ValueError("DataFrame 为空，无法写入")
    
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    
    # 清理数据类型：object 列统一处理
    df_clean = _sanitize_dtypes(df, preserve_str_cols=preserve_str_cols)
    
    # 使用 pyarrow 原生 API 写入（绕过 pandas 兼容性问题）
    pa, pq = _get_pyarrow()
    try:
        table = pa.Table.from_pandas(df_clean, preserve_index=index)
        pq.write_table(
            table,
            path,
            compression=compression
        )
    except Exception as e:
        # 如果失败，尝试无压缩写入（排除压缩算法问题）
        try:
            pq.write_table(table, path, compression="none")
            warnings.warn(f"压缩 {compression} 失败，已使用无压缩写入: {e}")
        except Exception as e2:
            raise IOError(f"Parquet 写入失败: {path}\n  错误1: {e}\n  错误2: {e2}")
    
    # 验证文件
    if not path.exists() or path.stat().st_size == 0:
        raise IOError(f"Parquet 文件写入后为空或不存在: {path}")
    
    return path


def load_parquet(
    path: Union[str, Path],
    columns: Optional[List[str]] = None,
    **kwargs
) -> pd.DataFrame:
    """
    安全读取 Parquet（支持列筛选）
    
    Args:
        path: 文件路径
        columns: 只读取指定列（节省内存）
        **kwargs: 传递给 pd.read_parquet 的额外参数
        
    Returns:
        pd.DataFrame
        
    Raises:
        FileNotFoundError: 文件不存在
        IOError: 读取失败
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Parquet 文件不存在: {path}")
    
    if path.stat().st_size == 0:
        raise IOError(f"Parquet 文件为空（0字节）: {path}")
    
    try:
        return pd.read_parquet(path, columns=columns, **kwargs)
    except Exception as e:
        # 降级：使用 pyarrow 直接读取
        try:
            pa, pq = _get_pyarrow()
            table = pq.read_table(path, columns=columns)
            return table.to_pandas(**kwargs)
        except Exception as e2:
            raise IOError(f"Parquet 读取失败: {path}\n  pandas: {e}\n  pyarrow: {e2}")


# =============================================================================
# 批量操作
# =============================================================================

def write_multiple(
    data_dict: Dict[str, pd.DataFrame],
    output_dir: Union[str, Path],
    compression: str = "zstd",
    filename_template: str = "{name}.parquet"
) -> Dict[str, Path]:
    """
    批量写入多个 DataFrame
    
    Args:
        data_dict: {文件名: DataFrame} 字典
        output_dir: 输出目录
        compression: 压缩算法
        filename_template: 文件名模板，{name} 替换为字典 key
        
    Returns:
        Dict[str, Path]: {key: 保存路径}
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    results = {}
    for name, df in data_dict.items():
        filename = filename_template.format(name=name)
        path = output_dir / filename
        results[name] = save_parquet(df, path, compression=compression)
    
    return results


def read_multiple(
    pattern: str,
    columns: Optional[List[str]] = None
) -> Dict[str, pd.DataFrame]:
    """
    批量读取匹配模式的 Parquet 文件
    
    Args:
        pattern: glob 模式，如 "market_data/2026/08/20/snapshots/*.parquet"
        columns: 只读取指定列
        
    Returns:
        Dict[str, pd.DataFrame]: {文件名: DataFrame}
    """
    files = sorted(Path().glob(pattern))
    results = {}
    for f in files:
        try:
            results[f.name] = load_parquet(f, columns=columns)
        except Exception as e:
            warnings.warn(f"跳过文件 {f.name}: {e}")
    return results


# =============================================================================
# 辅助函数
# =============================================================================

def _sanitize_dtypes(df: pd.DataFrame, preserve_str_cols: Optional[List[str]] = None) -> pd.DataFrame:
    """
    清理 DataFrame 数据类型，确保与 pyarrow 兼容
    
    Args:
        df: 要清理的 DataFrame
        preserve_str_cols: 强制保留为字符串的列名列表（如 ['symbol', 'code']）
        
    处理:
    - preserve_str_cols 列：强制保留字符串，前置补零
    - object 列：尝试转数值，失败则保留字符串
    - mixed 类型列：统一为字符串
    - 含 list/dict 的列：转为 JSON 字符串
    """
    df_clean = df.copy()
    preserve_str_cols = preserve_str_cols or []
    
    for col in df_clean.columns:
        dtype = df_clean[col].dtype
        
        if col in preserve_str_cols:
            # 强制保留字符串，并确保6位代码前置补零
            df_clean[col] = df_clean[col].astype(str)
            # 如果是纯数字字符串且长度<6，补零（如 '408' -> '000408'）
            df_clean[col] = df_clean[col].apply(
                lambda x: x.zfill(6) if pd.notna(x) and str(x).isdigit() and len(str(x)) < 6 else str(x) if pd.notna(x) else x
            )
            continue
        
        if dtype == 'object':
            # 尝试转换为数值
            try:
                converted = pd.to_numeric(df_clean[col], errors='coerce')
                # 如果大部分值能转换，保留数值列
                if converted.notna().sum() / len(df_clean) > 0.5:
                    df_clean[col] = converted
                else:
                    df_clean[col] = df_clean[col].astype(str)
            except:
                df_clean[col] = df_clean[col].astype(str)
        
        elif dtype.name == 'mixed':
            # 混合类型统一为字符串
            df_clean[col] = df_clean[col].astype(str)
        
        # 检查是否有 list/dict 类型数据
        sample = df_clean[col].dropna()
        if len(sample) > 0:
            first_val = sample.iloc[0]
            if isinstance(first_val, (list, dict, tuple)):
                import json
                df_clean[col] = df_clean[col].apply(
                    lambda x: json.dumps(x, ensure_ascii=False) if pd.notna(x) else None
                )
    
    return df_clean


def get_parquet_info(path: Union[str, Path]) -> dict:
    """
    获取 Parquet 文件元信息
    
    Returns:
        dict: {行数, 列数, 列名, 压缩, 文件大小, 创建时间}
    """
    path = Path(path)
    if not path.exists():
        return {}
    
    pa, pq = _get_pyarrow()
    table = pq.read_table(path)
    stat = path.stat()
    
    return {
        "path": str(path),
        "rows": table.num_rows,
        "columns": table.num_columns,
        "column_names": table.column_names,
        "compression": "unknown",  # 需要读取元数据
        "file_size_kb": round(stat.st_size / 1024, 2),
        "modified": pd.Timestamp(stat.st_mtime, unit='s').isoformat(),
    }


# =============================================================================
# 向后兼容：替换 pandas to_parquet 的快捷函数
# =============================================================================

def to_parquet_safe(df: pd.DataFrame, path: Union[str, Path], **kwargs) -> Path:
    """
    兼容 pandas API 的安全写入函数
    
    用法同 df.to_parquet(path, **kwargs)，但使用 pyarrow 原生引擎
    """
    compression = kwargs.pop('compression', 'zstd')
    index = kwargs.pop('index', False)
    return save_parquet(df, path, compression=compression, index=index, **kwargs)


# =============================================================================
# 测试
# =============================================================================

if __name__ == "__main__":
    # 测试写入/读取
    df_test = pd.DataFrame({
        'code': ['sh000001', 'sz399001'],
        'name': ['上证指数', '深证成指'],
        'price': [3904.25, 14003.19],
        'change_pct': [0.32, 0.71],
    })
    
    test_path = "/tmp/test_parquet_utils.parquet"
    
    # 写入
    save_parquet(df_test, test_path, compression='zstd')
    print(f"✅ 写入成功: {test_path}")
    
    # 读取
    df_read = load_parquet(test_path)
    print(f"✅ 读取成功: {len(df_read)} 行")
    print(df_read)
    
    # 信息
    info = get_parquet_info(test_path)
    print(f"\n📊 文件信息: {info}")
    
    # 清理
    os.remove(test_path)
    print("\n✅ 测试通过")
