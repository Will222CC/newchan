# -*- coding: utf-8 -*-
"""动态板块扫描器 - 从实时数据获取板块涨跌幅，避免硬编码

版本：1.0.0
功能：
  1. 从配置文件读取板块指数代码列表
  2. 通过腾讯API获取实时板块数据
  3. 按涨跌幅排序，动态识别领涨/领跌板块
  4. 支持盘中实时更新

使用方法：
    from dynamic_sector_scanner import DynamicSectorScanner
    scanner = DynamicSectorScanner()
    sectors = scanner.scan()  # 返回排序后的板块DataFrame
"""

import json
import pandas as pd
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

import sys
sys.path.insert(0, '/mnt/agents/output')
from market_analyzer.data.a_stock_data_apis import TencentQuoteAPI


# 默认板块指数代码配置（可通过配置文件覆盖）
DEFAULT_SECTOR_INDEX_CODES = [
    # 宽基指数
    "sh000001", "sz399001", "sz399006", "sh000688", "bj899050",
    "sh000016", "sh000300", "sh000905", "sh000852",
    # 医药医疗
    "sh000978", "sh000933", "sz399413", "sh000814",
    # 科技TMT
    "sh000998", "sz399610", "sh000942", "sh000943",
    # 新能源/资源
    "sh000941", "sh000948", "sh000819", "sh000820",
    # 消费
    "sh000807", "sh000808", "sh000809", "sh000810",
    "sh000811", "sh000812", "sh000813",
    # 金融地产
    "sz399440", "sz399441", "sz399974", "sh000816",
    # 工业制造
    "sh000818", "sh000817", "sh000942",
    # 红利/防御
    "sh000825", "sh000922", "sh000015",
    # 其他
    "sh000942", "sh000943", "sh000944",
]


class DynamicSectorScanner:
    """动态板块扫描器
    
    从实时行情API获取板块指数数据，动态识别领涨/领跌板块，
    避免在分析逻辑中硬编码板块名称。
    """
    
    VERSION = "1.0.0"
    
    def __init__(self, config_path: Optional[str] = None, batch_size: int = 400):
        """
        Args:
            config_path: 板块代码配置文件路径，None则使用默认配置
            batch_size: API批量请求大小
        """
        self.config_path = config_path
        self.batch_size = batch_size
        self.api = TencentQuoteAPI(batch_size=batch_size)
        self.sector_codes = self._load_sector_codes()
        self.last_scan_time = None
        self.last_result = None
    
    def _load_sector_codes(self) -> List[str]:
        """加载板块指数代码列表
        
        优先级：配置文件 > 默认配置
        """
        if self.config_path and Path(self.config_path).exists():
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    codes = config.get('sector_index_codes', [])
                    if codes:
                        print(f"[DynamicSector] 从配置加载 {len(codes)} 个板块代码")
                        return codes
            except Exception as e:
                print(f"[DynamicSector] 配置文件读取失败: {e}，使用默认配置")
        
        print(f"[DynamicSector] 使用默认配置 {len(DEFAULT_SECTOR_INDEX_CODES)} 个板块代码")
        return DEFAULT_SECTOR_INDEX_CODES.copy()
    
    def scan(self, top_n: int = 15) -> pd.DataFrame:
        """
        扫描板块指数实时数据
        
        Args:
            top_n: 返回前N个领涨/领跌板块
            
        Returns:
            DataFrame: 按涨跌幅排序的板块数据
            columns: [code, name, price, change_pct, volume, amount, rank]
        """
        print(f"\n[DynamicSector] 开始扫描 {len(self.sector_codes)} 个板块指数...")
        
        df = self.api.get_batch_quotes(self.sector_codes)
        
        if df.empty:
            print("[DynamicSector] 扫描失败，返回空数据")
            return pd.DataFrame()
        
        # 数据清洗
        numeric_cols = ['price', 'change_pct', 'volume', 'amount', 'turnover']
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # 过滤有效数据
        df_valid = df.dropna(subset=['change_pct', 'name'])
        df_valid = df_valid[df_valid['name'].str.len() > 0]
        df_valid = df_valid[df_valid['price'] > 0]
        
        # 按涨跌幅排序
        df_valid = df_valid.sort_values('change_pct', ascending=False).reset_index(drop=True)
        df_valid['rank'] = range(1, len(df_valid) + 1)
        
        # 标记方向
        df_valid['direction'] = df_valid['change_pct'].apply(
            lambda x: '领涨' if x > 1.5 else ('领跌' if x < -1.0 else '震荡')
        )
        
        self.last_scan_time = datetime.now()
        self.last_result = df_valid
        
        print(f"[DynamicSector] 扫描完成，有效板块 {len(df_valid)} 个")
        print(f"  领涨(>1.5%): {len(df_valid[df_valid['change_pct'] > 1.5])} 个")
        print(f"  领跌(<-1.0%): {len(df_valid[df_valid['change_pct'] < -1.0])} 个")
        
        return df_valid
    
    def get_leaders(self, df: Optional[pd.DataFrame] = None, n: int = 5) -> pd.DataFrame:
        """获取领涨板块"""
        df = df or self.last_result
        if df is None or df.empty:
            return pd.DataFrame()
        return df.head(n)[['code', 'name', 'change_pct', 'amount', 'rank']].copy()
    
    def get_laggards(self, df: Optional[pd.DataFrame] = None, n: int = 5) -> pd.DataFrame:
        """获取领跌板块"""
        df = df or self.last_result
        if df is None or df.empty:
            return pd.DataFrame()
        return df.tail(n)[['code', 'name', 'change_pct', 'amount', 'rank']].copy()
    
    def get_summary(self, df: Optional[pd.DataFrame] = None) -> Dict:
        """获取板块扫描摘要"""
        df = df or self.last_result
        if df is None or df.empty:
            return {}
        
        up_sectors = df[df['change_pct'] > 0]
        down_sectors = df[df['change_pct'] < 0]
        
        return {
            "scan_time": self.last_scan_time.strftime("%Y-%m-%d %H:%M:%S") if self.last_scan_time else None,
            "total_sectors": len(df),
            "up_sectors": len(up_sectors),
            "down_sectors": len(down_sectors),
            "avg_change": round(df['change_pct'].mean(), 2),
            "top_leader": {
                "name": df.iloc[0]['name'] if len(df) > 0 else None,
                "change_pct": round(df.iloc[0]['change_pct'], 2) if len(df) > 0 else None,
            },
            "top_laggard": {
                "name": df.iloc[-1]['name'] if len(df) > 0 else None,
                "change_pct": round(df.iloc[-1]['change_pct'], 2) if len(df) > 0 else None,
            },
            "leaders": self.get_leaders(df, n=5).to_dict('records'),
            "laggards": self.get_laggards(df, n=5).to_dict('records'),
        }
    
    def save_config(self, path: str, codes: List[str] = None):
        """保存板块代码配置到文件"""
        codes = codes or self.sector_codes
        config = {
            "sector_index_codes": codes,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": self.VERSION,
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        print(f"[DynamicSector] 配置已保存: {path}")


# 便捷函数
def scan_sectors() -> pd.DataFrame:
    """一键扫描板块"""
    scanner = DynamicSectorScanner()
    return scanner.scan()


if __name__ == "__main__":
    # 测试
    scanner = DynamicSectorScanner()
    df = scanner.scan()
    
    print("\n=== 领涨板块 TOP5 ===")
    print(scanner.get_leaders(df, n=5).to_string(index=False))
    
    print("\n=== 领跌板块 TOP5 ===")
    print(scanner.get_laggards(df, n=5).to_string(index=False))
    
    print("\n=== 摘要 ===")
    import json
    print(json.dumps(scanner.get_summary(df), ensure_ascii=False, indent=2))
