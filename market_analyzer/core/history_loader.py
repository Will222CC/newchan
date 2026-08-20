# -*- coding: utf-8 -*-
"""历史数据加载器 - 为需要历史数据的模块提供多日快照

支持的功能：
- 扫描本地parquet文件，按日期加载
- 提供连板分析所需的历史涨停数据
- 提供N日趋势分析所需的历史价格数据
- 提供板块轮动周期判断所需的历史数据
"""
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import pandas as pd


class HistoryLoader:
    """历史数据加载器
    
    数据加载优先级：
    1. 本地parquet文件（已标准化）
    2. 本地parquet文件（原始数据，需标准化）
    3. 数据库 daily_snapshot 表
    """
    
    def __init__(self, base_dir: str = "/mnt/agents/output/market_data"):
        self.base_dir = Path(base_dir)
        self._cache: Dict[str, pd.DataFrame] = {}  # date_str -> df
        self._available_dates: List[str] = []
        self._scan_available_dates()
    
    def _scan_available_dates(self):
        """扫描所有可用的历史数据日期"""
        dates = set()
        # 扫描 YYYY/MM/DD/YYYYMMDD.parquet 结构
        for parquet_file in self.base_dir.rglob("*.parquet"):
            # 从文件名提取日期
            match = re.search(r'(\d{8})\.parquet$', parquet_file.name)
            if match:
                dates.add(match.group(1))
        self._available_dates = sorted(dates, reverse=True)
    
    @property
    def available_dates(self) -> List[str]:
        """返回所有可用日期（降序）"""
        return self._available_dates.copy()
    
    def load_date(self, trade_date: str) -> Optional[pd.DataFrame]:
        """加载指定日期的数据（自动标准化列名）"""
        if trade_date in self._cache:
            return self._cache[trade_date]
        
        # 尝试标准路径
        year, month, day = trade_date[:4], trade_date[4:6], trade_date[6:]
        parquet_path = self.base_dir / year / month / day / f"{trade_date}.parquet"
        
        if not parquet_path.exists():
            for p in self.base_dir.rglob(f"{trade_date}.parquet"):
                parquet_path = p
                break
        
        if not parquet_path.exists():
            return None
        
        try:
            df = pd.read_parquet(parquet_path)
            # 对历史数据也进行标准化（处理中英文列名兼容）
            from .data_loader import DataLoader
            df = DataLoader()._standardize(df)
            self._cache[trade_date] = df
            return df
        except Exception as e:
            print(f"[HistoryLoader] 加载 {trade_date} 失败: {e}")
            return None
    
    def load_recent(self, end_date: str, days: int = 30) -> Dict[str, pd.DataFrame]:
        """加载最近N天的历史数据
        
        Args:
            end_date: 结束日期，如 "20260819"
            days: 加载天数（包含end_date）
        
        Returns:
            Dict[date_str, DataFrame]，按日期降序排列
        """
        result = {}
        end_idx = self._available_dates.index(end_date) if end_date in self._available_dates else 0
        
        for i in range(end_idx, min(end_idx + days, len(self._available_dates))):
            date_str = self._available_dates[i]
            df = self.load_date(date_str)
            if df is not None:
                result[date_str] = df
        
        return result
    
    def load_range(self, start_date: str, end_date: str) -> Dict[str, pd.DataFrame]:
        """加载日期范围内的数据
        
        Args:
            start_date: 开始日期，如 "20260810"
            end_date: 结束日期，如 "20260819"
        
        Returns:
            Dict[date_str, DataFrame]
        """
        result = {}
        for date_str in self._available_dates:
            if start_date <= date_str <= end_date:
                df = self.load_date(date_str)
                if df is not None:
                    result[date_str] = df
        return result
    
    # ------------------------------------------------------------------
    # 连板分析专用接口
    # ------------------------------------------------------------------
    
    def get_consecutive_limit_up(self, end_date: str, lookback_days: int = 30) -> Dict[str, List[str]]:
        """获取连板股票信息
        
        返回每个日期当天涨停的股票代码列表，用于判断连板高度。
        """
        history = self.load_recent(end_date, lookback_days)
        result = {}
        
        for date_str, df in history.items():
            stocks = df[df['分类'] == 'stock'] if '分类' in df.columns else df[df['category'] == 'stock']
            
            # 判断涨停：优先精确涨停，如全为False则回退到涨跌幅判断
            limit_up = pd.DataFrame()
            
            if '精确涨停' in stocks.columns and stocks['精确涨停'].sum() > 0:
                limit_up = stocks[stocks['精确涨停'] == True]
            elif 'is_limit_up_exact' in stocks.columns and stocks['is_limit_up_exact'].sum() > 0:
                limit_up = stocks[stocks['is_limit_up_exact'] == True]
            elif '是否涨停' in stocks.columns and stocks['是否涨停'].sum() > 0:
                limit_up = stocks[stocks['是否涨停'] == True]
            elif 'is_limit_up' in stocks.columns and stocks['is_limit_up'].sum() > 0:
                limit_up = stocks[stocks['is_limit_up'] == True]
            elif '涨跌幅' in stocks.columns:
                limit_up = stocks[stocks['涨跌幅'] >= 9.5]
            elif 'change_pct' in stocks.columns:
                limit_up = stocks[stocks['change_pct'] >= 9.5]
            
            # 兼容中英文代码列名
            if '代码' in limit_up.columns:
                result[date_str] = limit_up['代码'].tolist()
            elif 'code' in limit_up.columns:
                result[date_str] = limit_up['code'].tolist()
            else:
                result[date_str] = []
        
        return result
    
    def get_stock_history(self, code: str, end_date: str, days: int = 20) -> Optional[pd.DataFrame]:
        """获取单个股票的历史数据
        
        Args:
            code: 股票代码，如 "sh600000"
            end_date: 结束日期
            days: 回溯天数
        
        Returns:
            该股票最近N天的数据，按日期升序排列
        """
        history = self.load_recent(end_date, days)
        records = []
        
        for date_str in sorted(history.keys()):
            df = history[date_str]
            if '代码' in df.columns:
                stock = df[df['代码'] == code]
            else:
                stock = df[df['code'] == code]
            
            if len(stock) > 0:
                row = stock.iloc[0].to_dict()
                row['trade_date'] = date_str
                records.append(row)
        
        if not records:
            return None
        
        return pd.DataFrame(records)
    
    def get_index_history(self, index_code: str, end_date: str, days: int = 20) -> Optional[pd.DataFrame]:
        """获取指数历史数据"""
        history = self.load_recent(end_date, days)
        records = []
        
        for date_str in sorted(history.keys()):
            df = history[date_str]
            idx = df[df['分类'] == 'index'] if '分类' in df.columns else df[df['category'] == 'index']
            
            if '代码' in idx.columns:
                match = idx[idx['代码'] == index_code]
            else:
                match = idx[idx['code'] == index_code]
            
            if len(match) > 0:
                row = match.iloc[0].to_dict()
                row['trade_date'] = date_str
                records.append(row)
        
        if not records:
            return None
        
        return pd.DataFrame(records)


def build_history_context(end_date: str, base_dir: str = "/mnt/agents/output/market_data") -> Dict:
    """构建历史数据context，供分析模块使用
    
    Returns:
        context字典，包含：
        - history: Dict[date, DataFrame] 最近30天全市场数据
        - limit_up_history: Dict[date, List[code]] 最近30天涨停列表
        - available_dates: List[str] 可用日期列表
    """
    loader = HistoryLoader(base_dir)
    
    context = {
        "history": loader.load_recent(end_date, days=30),
        "limit_up_history": loader.get_consecutive_limit_up(end_date, lookback_days=30),
        "available_dates": loader.available_dates,
        "history_loader": loader,  # 供模块按需加载更多数据
    }
    
    return context
