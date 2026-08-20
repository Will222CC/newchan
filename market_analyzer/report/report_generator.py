# -*- coding: utf-8 -*-
"""
report_generator.py - 统一报告生成器
支持 Markdown 文本报告 + Apple Design HTML 可视化报表
"""
from typing import Dict, List, Any
import pandas as pd
from datetime import datetime
from ..core.base_module import AnalysisResult


class ReportGenerator:
    """策略报告生成器 - Markdown + HTML双模输出"""

    def __init__(self, trade_date: str = None):
        self.trade_date = trade_date or datetime.now().strftime("%Y%m%d")
        self.sections: List[str] = []
        self.module_results: List[AnalysisResult] = []

    # ==================== Markdown 报告 ====================

    def add_header(self, title: str = "A股市场复盘报告"):
        self.sections.append(f"# {title}\n")
        self.sections.append(f"**报告日期**: {self.trade_date}\n")
        self.sections.append("---\n")

    def add_module_result(self, result: AnalysisResult, level: int = 2):
        self.module_results.append(result)
        prefix = "#" * level
        self.sections.append(f"{prefix} {result.module_name}\n")
        self.sections.append(f"> **总结**: {result.summary}\n")

        if result.signals:
            self.sections.append(f"**异常信号**:\n")
            for sig in result.signals:
                self.sections.append(f"- {sig}\n")
            self.sections.append("\n")

        if result.tables:
            for table_name, table_df in result.tables.items():
                if len(table_df) > 0:
                    self.sections.append(f"**{table_name}**:\n")
                    self.sections.append(self._df_to_markdown(table_df))
                    self.sections.append("\n")

    def add_strategy(self, strategy: Dict[str, Any]):
        self.sections.append("## 明日策略\n")
        for key, value in strategy.items():
            self.sections.append(f"### {key}\n")
            if isinstance(value, dict):
                for k, v in value.items():
                    self.sections.append(f"- **{k}**: {v}\n")
            else:
                self.sections.append(f"{value}\n")
            self.sections.append("\n")

    def _df_to_markdown(self, df: pd.DataFrame) -> str:
        if len(df) == 0:
            return "（无数据）\n"
        return df.to_markdown(index=False) + "\n"

    def generate_markdown(self) -> str:
        return "\n".join(self.sections)

    def save_markdown(self, path: str):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(self.generate_markdown())

    # ==================== Apple Design HTML 报告 ====================

    def generate_html(self, hero_data: Dict[str, Any] = None, output_path: str = None) -> str:
        """
        生成Apple Design风格HTML报表
        
        Args:
            hero_data: 顶部Hero数据 {"index_name": "上证指数", "price": 2887.36, "change_pct": -0.43, "amount": 3125, "qualify": "缩量震荡"}
            output_path: 输出路径，默认 /mnt/agents/output/market_analyzer_report.html
        """
        from .html_assembler import assemble_html
        
        if output_path is None:
            output_path = f"/mnt/agents/output/market_analyzer_report_{self.trade_date}.html"
        
        return assemble_html(
            results=self.module_results,
            title="A股策略复盘",
            hero_data=hero_data,
            output_path=output_path
        )

    def generate(self) -> str:
        """默认返回Markdown报告（兼容旧接口）"""
        return self.generate_markdown()

    def save(self, path: str):
        """默认保存Markdown报告（兼容旧接口）"""
        self.save_markdown(path)


# ==================== 便捷函数 ====================

def generate_full_report(
    results: List[AnalysisResult],
    hero_data: Dict[str, Any] = None,
    trade_date: str = None,
    md_path: str = None,
    html_path: str = None
) -> Dict[str, str]:
    """
    一键生成完整报告（Markdown + HTML）
    
    Args:
        results: 各模块分析结果列表
        hero_data: Hero区域数据
        trade_date: 交易日期
        md_path: Markdown输出路径
        html_path: HTML输出路径
    
    Returns:
        {"markdown": path, "html": path}
    """
    gen = ReportGenerator(trade_date=trade_date)
    gen.add_header()
    
    for r in results:
        gen.add_module_result(r)
    
    date_str = trade_date or datetime.now().strftime("%Y%m%d")
    
    if md_path is None:
        md_path = f"/mnt/agents/output/market_analyzer_report_{date_str}.md"
    if html_path is None:
        html_path = f"/mnt/agents/output/market_analyzer_report_{date_str}.html"
    
    gen.save_markdown(md_path)
    gen.generate_html(hero_data=hero_data, output_path=html_path)
    
    return {"markdown": md_path, "html": html_path}


if __name__ == "__main__":
    print("report_generator.py - 统一报告生成器")
    print("支持: Markdown文本报告 + Apple Design HTML可视化报表")
