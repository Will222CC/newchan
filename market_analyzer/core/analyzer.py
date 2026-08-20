# -*- coding: utf-8 -*-
"""分析引擎：模块注册、调度与执行"""
from typing import Dict, List, Type, Optional, Any
import pandas as pd
import logging

from .base_module import BaseAnalysisModule, AnalysisResult

logger = logging.getLogger(__name__)


class MarketAnalyzer:
    """市场分析引擎"""

    def __init__(self, max_workers: int = 4):
        self.modules: Dict[str, BaseAnalysisModule] = {}
        self.module_classes: Dict[str, Type[BaseAnalysisModule]] = {}
        self.results: Dict[str, AnalysisResult] = {}
        self.max_workers = max_workers
        self.logger = logging.getLogger(self.__class__.__name__)

    def register(self, module_class: Type[BaseAnalysisModule], 
                 config: Optional[Dict[str, Any]] = None,
                 name: Optional[str] = None) -> 'MarketAnalyzer':
        instance = module_class(config=config)
        key = name or module_class.MODULE_NAME
        self.modules[key] = instance
        self.module_classes[key] = module_class
        self.logger.info(f"Registered module: {key}")
        return self

    def unregister(self, name: str) -> 'MarketAnalyzer':
        if name in self.modules:
            del self.modules[name]
            del self.module_classes[name]
        return self

    def execute(self, df: pd.DataFrame, 
                context: Optional[Dict[str, Any]] = None,
                parallel: bool = True,
                selected_modules: Optional[List[str]] = None) -> Dict[str, AnalysisResult]:
        modules_to_run = selected_modules or list(self.modules.keys())
        self.results = {}

        if parallel and len(modules_to_run) > 1:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = {}
                for name in modules_to_run:
                    if name not in self.modules:
                        continue
                    self.logger.info(f"[PARALLEL] Submitting module: {name}")
                    future = executor.submit(self._run_module, name, df, context)
                    futures[future] = name
                
                for future in as_completed(futures):
                    name = futures[future]
                    try:
                        result = future.result()
                        self.results[name] = result
                    except Exception as e:
                        self.logger.error(f"Module {name} failed: {e}")
                        import traceback
                        traceback.print_exc()
                        self.results[name] = None
        else:
            for name in modules_to_run:
                if name not in self.modules:
                    continue
                try:
                    self.logger.info(f"Executing module: {name}")
                    result = self.modules[name].analyze(df, context)
                    self.results[name] = result
                except Exception as e:
                    self.logger.error(f"Module {name} failed: {e}")
                    import traceback
                    traceback.print_exc()
                    self.results[name] = None

        return self.results

    def _run_module(self, name: str, df: pd.DataFrame, context: Optional[Dict[str, Any]]) -> AnalysisResult:
        """在线程池中运行单个模块"""
        return self.modules[name].analyze(df, context)

    def get_summary(self) -> Dict[str, str]:
        return {
            name: result.summary if result else "分析失败"
            for name, result in self.results.items()
        }

    def get_all_signals(self) -> List[Dict[str, Any]]:
        all_signals = []
        for name, result in self.results.items():
            if result and result.signals:
                for signal in result.signals:
                    all_signals.append({"module": name, "signal": signal})
        return all_signals

    def __repr__(self):
        return f"<MarketAnalyzer: modules={list(self.modules.keys())}>"
