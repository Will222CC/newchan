# -*- coding: utf-8 -*-
"""分析模块抽象基类"""
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
import pandas as pd
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


class AnalysisResult:
    """统一分析结果容器"""

    def __init__(self, module_name: str, data: Dict[str, Any], 
                 summary: str = "", signals: Optional[list] = None,
                 tables: Optional[Dict[str, pd.DataFrame]] = None):
        self.module_name = module_name
        self.data = data
        self.summary = summary
        self.signals = signals or []
        self.tables = tables or {}
        self.timestamp = datetime.now()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "module": self.module_name,
            "summary": self.summary,
            "signals": self.signals,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            "data": self.data
        }


class BaseAnalysisModule(ABC):
    """分析模块抽象基类"""

    MODULE_NAME = "base"
    MODULE_DESC = "基础分析模块"
    VERSION = "1.0.0"
    DEFAULT_CONFIG = {}

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = {**self.DEFAULT_CONFIG, **(config or {})}
        self.logger = logging.getLogger(self.__class__.__name__)
        self._validate_config()

    def _validate_config(self):
        pass

    @abstractmethod
    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        pass

    def pre_process(self, df: pd.DataFrame) -> pd.DataFrame:
        stock_df = df[df['分类'] == 'stock'].copy()
        if '涨跌幅' in stock_df.columns and '成交额(亿)' in stock_df.columns:
            stock_df['money_flow'] = stock_df['涨跌幅'] * stock_df['成交额(亿)']
        return stock_df

    def __repr__(self):
        return f"<{self.MODULE_NAME} v{self.VERSION}: {self.MODULE_DESC}>"
