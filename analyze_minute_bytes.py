#!/usr/bin/env python3
"""
分析 get_minute_time_data 原始字节协议
对比当日分时 vs 历史分时，推断正确解析方式
"""

import sys
sys.path.insert(0, "/mnt/agents/output")
from pytdx.hq import TdxHq_API
from pytdx.helper import get_price
import struct

HOST, PORT = '218.75.126.9', 7709

api = TdxHq_API()
with api.connect(HOST, PORT):
    # 获取当日分时原始字节
    from pytdx.parser.get_minute_time_data import GetMinuteTimeData
    cmd_today = GetMinuteTimeData(api.client, lock=api.lock)
    cmd_today.setParams(0, '000001')
    cmd_today.call_api()
    # 注意：call_api 返回的是 parseResponse 的结果，不是原始字节
    # 需要修改方式获取原始 body_buf

# 重新连接，手动获取原始响应
api2 = TdxHq_API()
api2.connect(HOST, PORT)
api2.setup()

# 手动发送当日分时请求
import struct
pkg = bytearray.fromhex(u'0c 1b 08 00 01 01 0e 00 0e 00 1d 05')
pkg.extend(struct.pack("<H6sI", 0, b'000001', 0))
api2.client.send(pkg)

# 接收响应头
head_buf = api2.client.recv(0x10)
_, _, _, zipsize, unzipsize = struct.unpack("<IIIHH", head_buf)
body_buf = bytearray()
while len(body_buf) < zipsize:
    buf = api2.client.recv(zipsize - len(body_buf))
    if not buf:
        break
    body_buf.extend(buf)

if zipsize != unzipsize:
    import zlib
    body_buf = zlib.decompress(body_buf)

print("=" * 60)
print("当日分时原始字节分析")
print("=" * 60)
print(f"body_buf length: {len(body_buf)} bytes")
print(f"body_buf hex (first 100): {body_buf[:100].hex()}")

num = struct.unpack("<H", body_buf[:2])[0]
print(f"num records: {num}")
print(f"expected bytes per record (if 3 get_price): ~{len(body_buf)/num:.1f}")

# 尝试不同的解析方式
print("\n--- 解析方式A: 原始代码 (3x get_price) ---")
pos = 4
for i in range(min(5, num)):
    price_raw, pos = get_price(body_buf, pos)
    reversed1, pos = get_price(body_buf, pos)
    vol, pos = get_price(body_buf, pos)
    print(f"  [{i}] price_raw={price_raw}, reversed1={reversed1}, vol={vol}")

# 尝试解析方式B: price=get_price, reversed1=skip 4, vol=struct I
print("\n--- 解析方式B: price=get_price, reversed1=skip 4, vol=struct I ---")
pos = 4
for i in range(min(5, num)):
    price_raw, pos = get_price(body_buf, pos)
    pos += 4
    try:
        vol_raw = struct.unpack("<I", body_buf[pos:pos+4])[0]
        pos += 4
        print(f"  [{i}] price_raw={price_raw}, vol_raw={vol_raw}")
    except:
        print(f"  [{i}] price_raw={price_raw}, vol_raw=ERROR at pos={pos}")
        break

# 尝试解析方式C: price=get_price, reversed1=struct H, vol=struct I
print("\n--- 解析方式C: price=get_price, reversed1=struct H, vol=struct I ---")
pos = 4
for i in range(min(5, num)):
    price_raw, pos = get_price(body_buf, pos)
    try:
        reversed1 = struct.unpack("<H", body_buf[pos:pos+2])[0]
        pos += 2
        vol_raw = struct.unpack("<I", body_buf[pos:pos+4])[0]
        pos += 4
        print(f"  [{i}] price_raw={price_raw}, reversed1={reversed1}, vol_raw={vol_raw}")
    except:
        print(f"  [{i}] price_raw={price_raw}, ERROR at pos={pos}")
        break

# 尝试解析方式D: price=get_price, reversed1=struct I, vol=struct I
print("\n--- 解析方式D: price=get_price, reversed1=struct I, vol=struct I ---")
pos = 4
for i in range(min(5, num)):
    price_raw, pos = get_price(body_buf, pos)
    try:
        reversed1 = struct.unpack("<I", body_buf[pos:pos+4])[0]
        pos += 4
        vol_raw = struct.unpack("<I", body_buf[pos:pos+4])[0]
        pos += 4
        print(f"  [{i}] price_raw={price_raw}, reversed1={reversed1}, vol_raw={vol_raw}")
    except:
        print(f"  [{i}] price_raw={price_raw}, ERROR at pos={pos}")
        break

# 获取历史分时原始字节对比
print("\n" + "=" * 60)
print("历史分时原始字节分析 (对比)")
print("=" * 60)

pkg2 = bytearray.fromhex(u'0c 01 30 00 01 01 0d 00 0d 00 b4 0f')
pkg2.extend(struct.pack("<IB6s", 20260819, 0, b'000001'))
api2.client.send(pkg2)

head_buf2 = api2.client.recv(0x10)
_, _, _, zipsize2, unzipsize2 = struct.unpack("<IIIHH", head_buf2)
body_buf2 = bytearray()
while len(body_buf2) < zipsize2:
    buf = api2.client.recv(zipsize2 - len(body_buf2))
    if not buf:
        break
    body_buf2.extend(buf)

if zipsize2 != unzipsize2:
    import zlib
    body_buf2 = zlib.decompress(body_buf2)

print(f"body_buf length: {len(body_buf2)} bytes")
print(f"body_buf hex (first 100): {body_buf2[:100].hex()}")

num2 = struct.unpack("<H", body_buf2[:2])[0]
print(f"num records: {num2}")
print(f"expected bytes per record (if 3 get_price): ~{len(body_buf2)/num2:.1f}")

print("\n--- 历史分时原始解析 (3x get_price) ---")
pos = 6
for i in range(min(5, num2)):
    price_raw, pos = get_price(body_buf2, pos)
    reversed1, pos = get_price(body_buf2, pos)
    vol, pos = get_price(body_buf2, pos)
    print(f"  [{i}] price_raw={price_raw}, reversed1={reversed1}, vol={vol}")

api2.disconnect()

# 计算累计价格
print("\n--- 当日分时累计价格对比 ---")
print("原始方式累计:")
pos = 4
last_price = 0
for i in range(min(10, num)):
    price_raw, pos = get_price(body_buf, pos)
    reversed1, pos = get_price(body_buf, pos)
    vol, pos = get_price(body_buf, pos)
    last_price += price_raw
    print(f"  [{i}] raw={price_raw:4d}, cum_price={last_price/100:.2f}, vol={vol}")

print("\n--- 历史分时累计价格对比 ---")
pos = 6
last_price = 0
for i in range(min(10, num2)):
    price_raw, pos = get_price(body_buf2, pos)
    reversed1, pos = get_price(body_buf2, pos)
    vol, pos = get_price(body_buf2, pos)
    last_price += price_raw
    print(f"  [{i}] raw={price_raw:4d}, cum_price={last_price/100:.2f}, vol={vol}")
