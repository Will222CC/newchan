# -*- coding: utf-8 -*-
"""数据加载与预处理 - 集成 markets.py 分类体系 + 四层数据获取策略"""
import pandas as pd
import numpy as np
from typing import Optional, Dict, Any
import logging
from market_analyzer.data.markets import get_code_category, get_limit_pct

logger = logging.getLogger(__name__)

# market 字段 -> 交易所映射
MARKET_EXCHANGE_MAP = {
    '1': 'sh',
    '51': 'sz',
    '62': 'bj'
}

EXCHANGE_NAME_MAP = {
    'sh': '沪市',
    'sz': '深市',
    'bj': '北交所'
}


class DataLoader:
    """标准化数据加载器 - 集成 markets.py 分类体系 + 四层数据获取"""

    def __init__(self, file_path: Optional[str] = None, use_provider: bool = True):
        """
        Args:
            file_path: 本地parquet文件路径
            use_provider: 是否启用四层数据获取策略（本地→缓存→在线→pytdx）
        """
        self.file_path = file_path
        self.raw_df: Optional[pd.DataFrame] = None
        self.df: Optional[pd.DataFrame] = None
        self.use_provider = use_provider
        self._provider = None
        
        if use_provider:
            try:
                import sys
                sys.path.insert(0, '/mnt/agents/output')
                from market_analyzer.data.data_provider import DataProvider
                self._provider = DataProvider()
                logger.info("DataProvider initialized (四层数据获取策略)")
            except Exception as e:
                logger.warning(f"DataProvider initialization failed: {e}")
                self._provider = None

    def load_parquet(self, path: Optional[str] = None) -> pd.DataFrame:
        """
        加载本地parquet文件，失败时降级到在线数据
        
        优先级：
        L1: 本地parquet文件
        L2: 四层数据获取策略（缓存→在线→pytdx）
        """
        path = path or self.file_path
        
        # L1: 尝试本地文件
        if path:
            try:
                self.raw_df = pd.read_parquet(path)
                self.df = self._standardize(self.raw_df)
                logger.info(f"Loaded local parquet: {path} ({len(self.df)} rows)")
                return self.df
            except Exception as e:
                logger.warning(f"Local parquet load failed: {e}")
        
        # L2: 降级到四层数据获取策略
        if self._provider:
            logger.info("Falling back to DataProvider (L2-L4)")
            self.df = self._provider.get_all_market_data().get("stocks")
            if self.df is not None and not self.df.empty:
                self.raw_df = self.df.copy()
                self.df = self._standardize(self.df)
                return self.df
        
        raise ValueError("No data source available (local file and DataProvider both failed)")

    def load_from_provider(self, data_type: str = "stocks") -> pd.DataFrame:
        """
        直接从 DataProvider 获取数据（不依赖本地文件）
        
        Args:
            data_type: 数据类型，可选 "stocks", "index", "etf", "all"
        
        Returns:
            标准化后的 DataFrame
        """
        if not self._provider:
            raise ValueError("DataProvider not available")
        
        if data_type == "all":
            data = self._provider.get_all_market_data()
            # 合并所有数据
            dfs = []
            for k, v in data.items():
                if v is not None and not v.empty:
                    v_copy = v.copy()
                    v_copy['_source'] = k
                    dfs.append(v_copy)
            if dfs:
                self.raw_df = pd.concat(dfs, ignore_index=True)
            else:
                self.raw_df = pd.DataFrame()
        elif data_type == "index":
            self.raw_df = self._provider.get_index_quotes()
        elif data_type == "etf":
            self.raw_df = self._provider.get_etf_quotes()
        else:
            self.raw_df = self._provider.get_realtime_quotes([
                "sh600519", "sh601127", "sh601398", "sh601288",
                "sz000001", "sz300750", "sz002594", "sz000858",
                "sh600036", "sh600900", "sh601899", "sh601012",
            ])
        
        self.df = self._standardize(self.raw_df)
        return self.df

    def _standardize(self, df: pd.DataFrame) -> pd.DataFrame:
        data = df.copy()
        data.columns = [c.lower().strip() for c in data.columns]

        # 1. 数值类型修正
        numeric_cols = ['price', 'open', 'high', 'low', 'change_pct', 
                       'amount_yi', 'turnover', 'pe_ttm', 'pb', 
                       'mkt_cap_float_yi', 'mkt_cap_total_yi', 'volume_ratio']
        for col in numeric_cols:
            if col in data.columns:
                data[col] = pd.to_numeric(data[col], errors='coerce')

        bool_cols = ['is_limit_up', 'is_limit_down', 'is_limit_up_exact', 'is_limit_down_exact']
        for col in bool_cols:
            if col in data.columns:
                data[col] = data[col].fillna(False).astype(bool)

        # 2. 使用 markets.py 进行代码分类（备用验证）
        if '_raw_code' in data.columns:
            data['category_by_markets'] = data['_raw_code'].apply(get_code_category)
            # 如果快照分类与 markets.py 不一致，以 markets.py 为准
            if 'category' in data.columns:
                mismatch = data['category'] != data['category_by_markets']
                if mismatch.sum() > 0:
                    logger.warning(f"Category mismatch: {mismatch.sum()} records")
                data.loc[mismatch, 'category'] = data.loc[mismatch, 'category_by_markets']

        # 3. 交易所识别
        if 'market' in data.columns:
            data['exchange'] = data['market'].map(MARKET_EXCHANGE_MAP)
            data['exchange_name'] = data['exchange'].map(EXCHANGE_NAME_MAP)

        # 4. 板块类型精细化（基于代码前缀）
        if '_raw_code' in data.columns:
            def get_board_from_code(raw_code):
                if pd.isna(raw_code):
                    return '其他'
                code = raw_code.lower().strip()
                # 提取数字部分
                num_part = ''.join(c for c in code if c.isdigit())
                if not num_part:
                    return '其他'
                prefix = num_part[:2] if len(num_part) >= 2 else num_part
                if prefix in ['60', '00']:
                    return '主板'
                elif prefix in ['68', '69']:
                    return '科创板'
                elif prefix in ['30']:
                    return '创业板'
                elif prefix in ['43', '83', '87', '88', '92']:
                    return '北交所'
                else:
                    return '其他'
            data['board_type_calc'] = data['_raw_code'].apply(get_board_from_code)

        # 5. 涨跌幅限制（基于 markets.py）
        if '_raw_code' in data.columns and 'close_yesterday' in data.columns:
            data['limit_pct'] = data['_raw_code'].apply(get_limit_pct)
            data['limit_up_price'] = data.apply(
                lambda r: round(r['close_yesterday'] * (1 + r['limit_pct']/100), 2) 
                if r['close_yesterday'] > 0 else 0, axis=1
            )
            data['limit_down_price'] = data.apply(
                lambda r: round(r['close_yesterday'] * (1 - r['limit_pct']/100), 2)
                if r['close_yesterday'] > 0 else 0, axis=1
            )

        # 6. 计算衍生字段
        if 'change_pct_calc' not in data.columns and 'price' in data.columns and 'close_yesterday' in data.columns:
            data['change_pct_calc'] = (data['price'] / data['close_yesterday'] - 1) * 100

        # 7. 分类标记
        if 'category' in data.columns:
            data['is_stock'] = data['category'] == 'stock'
            data['is_fund'] = data['category'] == 'fund'
            data['is_bond'] = data['category'] == 'bond'
            data['is_index'] = data['category'] == 'index'

        # 8. 市值分档
        if 'mkt_cap_float_yi' in data.columns:
            data['cap_tier'] = pd.cut(
                data['mkt_cap_float_yi'],
                bins=[0, 50, 100, 500, 1000, float('inf')],
                labels=['微盘', '小盘', '中盘', '大盘', '超大盘'],
                include_lowest=True
            )

        # 9. 涨跌幅分档
        if 'change_pct' in data.columns:
            data['change_tier'] = pd.cut(
                data['change_pct'],
                bins=[-float('inf'), -10, -7, -5, 0, 5, 7, 10, float('inf')],
                labels=['跌停区', '大跌', '中跌', '小跌', '小涨', '中涨', '大涨', '涨停区'],
                include_lowest=True
            )

        # 10. 列名中文化（供下游模块统一使用中文列名）
        COL_RENAME = {
            'name': '名称',
            'code': '代码',
            'price': '现价',
            'open': '开盘价',
            'high': '最高价',
            'low': '最低价',
            'change_pct': '涨跌幅',
            'change': '涨跌额',
            'amount_yi': '成交额(亿)',
            'amount': '成交额',
            'turnover': '换手率',
            'volume': '成交量',
            'volume_ratio': '量比',
            'bid_volume': '外盘',
            'ask_volume': '内盘',
            'mkt_cap_float_yi': '流通市值(亿)',
            'mkt_cap_total_yi': '总市值(亿)',
            'pe_ttm': 'PE(TTM)',
            'pe_static': 'PE(静态)',
            'pe_dynamic': 'PE(动态)',
            'pb': 'PB',
            'board_type': '板块',
            'board_type_calc': '板块(计算)',
            'cap_tier': '市值档',
            'category': '分类',
            'exchange': '交易所',
            'exchange_name': '交易所名称',
            'avg_price': '均价',
            'amplitude': '振幅',
            'close_yesterday': '昨收',
            'limit_up': '涨停价',
            'limit_down': '跌停价',
            'limit_up_price': '涨停价(计算)',
            'limit_down_price': '跌停价(计算)',
            'is_limit_up': '是否涨停',
            'is_limit_down': '是否跌停',
            'is_limit_up_exact': '精确涨停',
            'is_limit_down_exact': '精确跌停',
            'snapshot_time': '快照时间',
            'trade_date': '交易日期',
        }
        data = data.rename(columns={k: v for k, v in COL_RENAME.items() if k in data.columns})

        logger.info(f"Data standardized: {len(data)} rows, {len(data.columns)} columns")
        return data

    def get_stock_universe(self) -> pd.DataFrame:
        if self.df is None:
            raise ValueError("Data not loaded")
        return self.df[self.df['分类'] == 'stock'].copy()

    def get_index_universe(self) -> pd.DataFrame:
        if self.df is None:
            raise ValueError("Data not loaded")
        return self.df[self.df['分类'] == 'index'].copy()

    def get_exchange_breakdown(self) -> Dict[str, pd.DataFrame]:
        """按交易所拆分数据"""
        if self.df is None:
            raise ValueError("Data not loaded")
        return {
            'sh': self.df[self.df['交易所'] == 'sh'].copy(),
            'sz': self.df[self.df['交易所'] == 'sz'].copy(),
            'bj': self.df[self.df['交易所'] == 'bj'].copy()
        }

    # =====================================================================
    # 盘后数据补全 - 集成 DataProvider 所有数据类型
    # =====================================================================

    def post_market_complete(self, watchlist: list = None, save_dir: str = None) -> Dict[str, Any]:
        """
        盘后数据补全工作流
        
        补全以下数据类型：
        1. 历史K线（日/周/月/分钟）
        2. 除权除息数据
        3. 财务数据（资产负债表/利润表/现金流/股本结构）
        4. 板块成分数据（行业/概念/风格）
        5. 资金流向（大单/超大单/历史资金流）
        6. 逐笔成交明细
        7. 市场统计（涨跌家数/涨停跌停数/总成交额）
        
        Args:
            watchlist: 观察清单股票代码，如 ['sh600519', 'sz000001']
            save_dir: 保存目录
            
        Returns:
            补全结果字典
        """
        if not self._provider:
            raise ValueError("DataProvider not available, cannot run post-market completion")
        
        watchlist = watchlist or [
            "sh600519", "sz000001", "sz300750", "sh601127",
            "sh601398", "sh600036", "sz002594", "sz000858",
        ]
        
        return self._provider.post_market_complete(watchlist, save_dir)

    def get_kline(self, code: str, period: str = "day", num: int = 500) -> pd.DataFrame:
        """获取历史K线（日/周/月/分钟）"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_kline(code, period=period, num=num)

    def get_xdxr(self, code: str) -> pd.DataFrame:
        """获取除权除息数据"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_xdxr(code)

    def get_finance(self, code: str) -> pd.DataFrame:
        """获取财务数据"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_finance(code)

    def get_fund_flow(self, code: str) -> pd.DataFrame:
        """获取资金流向"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_fund_flow(code)

    def get_transaction(self, code: str, start: int = 0, count: int = 800) -> pd.DataFrame:
        """获取逐笔成交"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_transaction(code, start=start, count=count)

    def get_market_stat(self) -> pd.DataFrame:
        """获取市场统计"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_market_stat()

    def get_all_blocks(self) -> Dict[str, pd.DataFrame]:
        """获取所有板块数据"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        return self._provider.get_all_blocks()

    def get_security_list(self) -> pd.DataFrame:
        """获取全市场股票列表"""
        if not self._provider:
            raise ValueError("DataProvider not available")
        # 合并上海和深圳
        sh = self._provider.get_security_list(market="SH", start=0)
        sz = self._provider.get_security_list(market="SZ", start=0)
        if not sh.empty and not sz.empty:
            return pd.concat([sh, sz], ignore_index=True)
        return sh if not sh.empty else sz
