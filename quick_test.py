#!/usr/bin/env python3
import sys
sys.path.insert(0, "/mnt/agents/output")
from pytdx.hq import TdxHq_API
from pytdx_patched_utils import PatchedTdxHq_API, safe_to_df
import time

api = PatchedTdxHq_API()
conn = api.connect("218.75.126.9", 7709)
print(f"Connection result: {conn}")
print(f"Client: {api.client}")

if api.client:
    # 测试1: get_security_quotes
    print("\n=== get_security_quotes ===")
    try:
        raw = api.get_security_quotes([(0, "000001"), (1, "600000")])
        print(f"raw type: {type(raw)}, count: {len(raw) if raw else 'N/A'}")
        if raw:
            print(f"first item keys: {list(raw[0].keys())[:10]}...")
            df = api.safe_to_df(raw)
            print(f"df shape: {df.shape}")
            if not df.empty:
                print(df[["code", "price", "last_close", "limit_up", "limit_down"]].to_string(index=False))
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    
    # 测试2: get_security_bars
    print("\n=== get_security_bars ===")
    try:
        raw2 = api.get_security_bars(9, 0, "000001", 0, 5)
        print(f"raw type: {type(raw2)}, count: {len(raw2) if raw2 else 'N/A'}")
        if raw2:
            df2 = api.safe_to_df(raw2)
            print(f"df shape: {df2.shape}")
            if not df2.empty:
                print(df2[["datetime", "close", "vol"]].to_string(index=False))
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    
    # 测试3: get_minute_time_data
    print("\n=== get_minute_time_data ===")
    try:
        raw3 = api.get_minute_time_data(0, "000001")
        print(f"raw type: {type(raw3)}, count: {len(raw3) if raw3 else 'N/A'}")
        if raw3:
            prices = [x["price"] for x in raw3]
            vols = [x["vol"] for x in raw3]
            print(f"price range: {min(prices):.2f} ~ {max(prices):.2f}")
            print(f"vol range: {min(vols)} ~ {max(vols)}")
            neg_vols = [v for v in vols if v < 0]
            print(f"negative vols: {len(neg_vols)}")
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    
    # 测试4: get_volume(0)
    print("\n=== get_volume(0) ===")
    from pytdx.helper import get_volume
    print(f"get_volume(0) = {get_volume(0)}")
    
    api.disconnect()
else:
    print("Connection failed!")
