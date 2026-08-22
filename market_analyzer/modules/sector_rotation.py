# -*- coding: utf-8 -*-
"""板块轮动分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class SectorRotationModule(BaseAnalysisModule):
    """板块轮动与风格诊断：市值风格、估值风格、板块热力"""
    MODULE_NAME = "sector_rotation"
    MODULE_DESC = "板块轮动与风格分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "top_n_sector": 50,
    }

    SECTOR_KEYWORDS = {
        '银行': ['银行', '招商银行', '平安银行'],
        '非银金融': ['证券', '保险', '中信建投', '中国平安'],
        '医药生物': ['医药', '药业', '生物', '医疗', '康德', '迈瑞'],
        '电子': ['电子', '半导体', '芯片', '中芯', '兆易创新'],
        '计算机': ['软件', '信息', '计算机', '金山', '用友'],
        '新能源': ['新能源', '光伏', '锂电', '宁德', '隆基'],
        '汽车': ['汽车', '比亚迪', '赛力斯', '整车'],
        '食品饮料': ['食品', '饮料', '白酒', '茅台', '五粮液'],
        '有色金属': ['有色', '稀土', '锂业', '铜业', '铝业'],
        '机械设备': ['机械', '设备', '机器人', '精工'],
        '化工': ['化工', '化学', '材料', '万华'],
        '传媒': ['传媒', '游戏', '影视', '分众'],
        '通信': ['通信', '电信', '中兴', '移动'],
        '房地产': ['地产', '万科', '保利', '招商蛇口'],
        '军工': ['军工', '航空', '航天', '船舶', '电科'],
    }

    def _get_real_sector_blocks(self) -> Dict[str, pd.DataFrame]:
        """通过 DataProvider 获取真实板块成分（L4 pytdx）"""
        try:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            from market_analyzer.data.data_provider import DataProvider
            provider = DataProvider(enable_online=False, enable_pytdx=True)
            blocks = provider.get_all_blocks()
            return blocks
        except Exception as e:
            print(f"[SectorRotation] 获取真实板块失败: {e}")
            return {}

    def _classify_sector(self, name_series: pd.Series, code_series: pd.Series = None) -> pd.Series:
        """行业分类：优先使用真实板块成分，降级到关键词匹配"""
        # 尝试获取真实板块成分
        real_blocks = self._get_real_sector_blocks()
        
        if real_blocks and code_series is not None:
            # 构建代码→行业的映射
            code_to_sector = {}
            for block_name, block_df in real_blocks.items():
                if 'code' in block_df.columns:
                    for _, row in block_df.iterrows():
                        code = str(row['code']).zfill(6)
                        sector = row.get('blockname', block_name)
                        if code not in code_to_sector:
                            code_to_sector[code] = []
                        code_to_sector[code].append(sector)
            
            # 为每个股票分配行业（取第一个匹配）
            def get_sector_from_block(code):
                code_str = str(code).replace('sh', '').replace('sz', '').replace('bj', '').replace('.', '').zfill(6)
                sectors = code_to_sector.get(code_str, [])
                return sectors[0] if sectors else None
            
            block_sectors = code_series.apply(get_sector_from_block)
            # 未匹配到的用关键词补充
            mask = block_sectors.isna()
            if mask.any():
                block_sectors.loc[mask] = name_series.loc[mask].apply(self._match_by_keywords)
            return block_sectors
        
        # 降级到关键词匹配
        return name_series.apply(self._match_by_keywords)

    def _match_by_keywords(self, name):
        """关键词匹配行业"""
        if pd.isna(name):
            return '其他'
        for sector, keywords in self.SECTOR_KEYWORDS.items():
            if any(kw in name for kw in keywords):
                return sector
        return '其他'

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        if '市值档' in stock_df.columns:
            cap_perf = stock_df.groupby('市值档', observed=False).agg({
                '涨跌幅': ['mean', 'median', 'count'],
                '成交额(亿)': 'sum',
                '换手率': 'mean'
            }).round(2)
            # 扁平化多级列名
            cap_perf.columns = ['_'.join(col).strip('_') if isinstance(col, tuple) else col for col in cap_perf.columns]
            data['cap_style'] = cap_perf.to_dict()

            cap_means = stock_df.groupby('市值档', observed=False)['涨跌幅'].mean()
            if len(cap_means) >= 3:
                if cap_means.get('大盘', -999) > cap_means.get('小盘', 999):
                    style_bias = "大盘蓝筹防御"
                else:
                    style_bias = "小盘成长杀跌"
                data['style_bias'] = style_bias

        if 'PE(TTM)' in stock_df.columns:
            stock_df['pe_tier'] = pd.cut(
                stock_df['PE(TTM)'],
                bins=[-float('inf'), 0, 15, 30, 50, 100, float('inf')],
                labels=['亏损', '低估值(<15)', '中低估值(15-30)', '中估值(30-50)', '高估值(50-100)', '极高估值(>100)']
            )
            pe_perf = stock_df.groupby('pe_tier', observed=False)['涨跌幅'].mean().round(2).to_dict()
            data['pe_style'] = pe_perf

        if '板块' in stock_df.columns:
            agg_dict = {
                '涨跌幅': ['mean', 'median'],
                '成交额(亿)': 'sum',
            }
            # 容错：换手率列可能不存在
            if '换手率' in stock_df.columns:
                agg_dict['换手率'] = 'mean'
            board_perf = stock_df.groupby('板块', observed=False).agg(agg_dict).round(2)
            # 扁平化多级列名
            board_perf.columns = ['_'.join(col).strip('_') if isinstance(col, tuple) else col for col in board_perf.columns]
            data['board_perf'] = board_perf.to_dict()

        stock_df['行业'] = self._classify_sector(stock_df['名称'], stock_df.get('代码'))
        sector_perf = stock_df.groupby('行业', observed=False).agg({
            '涨跌幅': 'mean',
            '成交额(亿)': 'sum',
            '名称': 'count'
        }).round(2)
        sector_perf.columns = ['avg_change', 'total_amount', 'count']
        sector_perf = sector_perf[sector_perf['count'] >= 3]
        sector_perf = sector_perf.sort_values('avg_change', ascending=False)
        data['sector_leader'] = sector_perf.head(self.config['top_n_sector']).to_dict('index')
        data['sector_laggard'] = sector_perf.tail(self.config['top_n_sector']).to_dict('index')

        if 'board_perf' in data:
            board_changes = {k: v for k, v in data['board_perf'].get('涨跌幅_mean', {}).items()}
            if board_changes.get('科创板', 0) < -5 and board_changes.get('主板', 0) > -3:
                signals.append("科创板大幅跑输主板，科技成长遭遇流动性危机")

        leader = list(data.get('sector_leader', {}).keys())[:3]
        laggard = list(data.get('sector_laggard', {}).keys())[-3:]
        summary = f"风格：{data.get('style_bias', '未知')}；领涨：{','.join(leader)}；领跌：{','.join(laggard)}"

        tables = {
            "行业热力": sector_perf.head(10).reset_index() if len(sector_perf) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
