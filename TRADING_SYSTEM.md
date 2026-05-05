# ETH 永续合约交易系统

## 系统概览

| 项目 | 值 |
|------|-------|
| **交易所** | OKX（模拟盘模式） |
| **交易对** | ETH-USDT-SWAP（永续合约） |
| **时间周期** | 15 分钟 K 线 |
| **策略** | Supertrend + 双 DEMA 隧道 |
| **杠杆** | 100x 全仓模式 |
| **轮询间隔** | 5 秒 |
| **初始资金** | 5,000 USDT |

---

## 系统架构

```
main.py（入口）
  └── BotRunner（bot/runner.py）—— 主循环
        ├── ExchangeClient（bot/exchange.py）    # OKX REST API 客户端
        ├── BotState（bot/state.py）             # JSON 状态持久化
        ├── OrderExecutor（bot/executor.py）     # 限价优先下单执行器
        └── 策略引擎
              ├── bot/indicators.py             # Supertrend、DEMA、ADX 指标计算
              ├── bot/strategy.py               # 入场/出场信号评估
              ├── bot/position_sizing.py         # 保证金/杠杆仓位计算
              └── bot/order_side.py             # OKX 订单方向解析
```

---

## 交易策略

### 核心指标

**1. Supertrend（ATR 周期=8，乘数=4.0）**

与 TradingView/OKX 内置 Pine Script v4 完全一致的实现：
```
basic_upper = hl2 + multiplier * ATR(8)    // 基础上轨
basic_lower = hl2 - multiplier * ATR(8)    // 基础下轨

// 带追踪逻辑的最终轨道
final_lower = close[1] > prev_lower ? max(basic_lower, prev_lower) : basic_lower
final_upper = close[1] < prev_upper ? min(basic_upper, prev_upper) : basic_upper

// 方向翻转
if prev_dir == -1 and close > prev_upper: direction = +1（看多）
if prev_dir == +1 and close < prev_lower: direction = -1（看空）

// Supertrend 线
if direction == +1: ST = final_lower（支撑线）
if direction == -1: ST = final_upper（阻力线）
```

**2. 双 DEMA 隧道（短周期=144，长周期=169）**

```
DEMA(144) = 2 * EMA(144) - EMA(EMA(144))
DEMA(169) = 2 * EMA(169) - EMA(EMA(169))

tunnel_up = max(DEMA(144), DEMA(169))   // 隧道上界
tunnel_dn = min(DEMA(144), DEMA(169))   // 隧道下界
```

**3. 成交量过滤**

```
vol_sma_20 = SMA(volume, 20)
valid_volume = volume >= vol_multiplier * vol_sma_20   // vol_multiplier = 0.75
```

**4. K 线强度过滤**

```
bar_range = high - low
// 做多：收盘价必须在 K 线上部 60%
strength = (close - low) / bar_range >= 0.60
// 做空：收盘价必须在 K 线下部 60%
strength = (high - close) / bar_range >= 0.60
```

---

## 入场条件

### 做多入场（LONG）

以下所有条件必须在**同一根已收盘 K 线**上同时满足：

1. **隧道突破**：前一根收盘价 <= 前一根 tunnel_up 且当前收盘价 > 当前 tunnel_up
2. **Supertrend 方向**：SUPERTd == +1（看多）
3. **成交量过滤**：volume >= 0.75 * vol_sma_20
4. **K 线强度**：(close - low) / (high - low) >= 0.60
5. **止损距离**：止损价在入场价 0.50% 以内

```python
# 来自 bot/strategy.py
if (prev_close <= prev_tunnel_up and close > tunnel_up) and st_dir == 1:
    sl = min(key_bar.low, key_bar.tunnel_dn)
    min_sl = close * (1.0 - 0.0050)
    if sl > min_sl:
        sl = min_sl
    return EntrySignal(side="LONG", key_bar=key_bar, stop_loss_price=sl)
```

### 做空入场（SHORT）

以下所有条件必须在**同一根已收盘 K 线**上同时满足：

1. **隧道跌破**：前一根收盘价 >= 前一根 tunnel_dn 且当前收盘价 < 当前 tunnel_dn
2. **Supertrend 方向**：SUPERTd == -1（看空）
3. **成交量过滤**：volume >= 0.75 * vol_sma_20
4. **K 线强度**：(high - close) / (high - low) >= 0.60
5. **止损距离**：止损价在入场价 0.50% 以内

```python
if (prev_close >= prev_tunnel_dn and close < tunnel_dn) and st_dir == -1:
    sl = max(key_bar.high, key_bar.tunnel_up)
    min_sl = close * (1.0 + 0.0050)
    if sl < min_sl:
        sl = min_sl
    return EntrySignal(side="SHORT", key_bar=key_bar, stop_loss_price=sl)
```

---

## 出场条件

### 主要出场：Supertrend 方向翻转（ST_FLIP）

```
持多仓：当 SUPERTd 从 +1 变为 -1 时出场
持空仓：当 SUPERTd 从 -1 变为 +1 时出场
```

这种出场方式让盈利单跑得更远 —— 只有在趋势真正反转时才出场。

### 止损出场

**检测方式**：检查入场后的每根 K 线，如果做多时最低价跌破止损价，或做空时最高价突破止损价，则触发止损。

```python
# 来自 bot/strategy.py
def check_stop_loss_hit(df, entry_idx, current_idx, position_side, stop_loss_price):
    bars_since_entry = df.iloc[entry_idx + 1 : current_idx + 1]
    if position_side == "LONG":
        return (bars_since_entry["low"] <= stop_loss_price).any()
    else:
        return (bars_since_entry["high"] >= stop_loss_price).any()
```

### 止损价位设定

| 持仓方向 | 止损价计算方式 |
|----------|----------------------|
| 做多 | `min(K线最低价, tunnel_dn)` 上限为 `入场价 * 0.995` |
| 做空 | `max(K线最高价, tunnel_up)` 下限为 `入场价 * 1.005` |

0.50% 的上限（`min_stop_distance_pct`）防止止损过紧被正常价格波动触发。

---

## 仓位计算

```python
# 来自 bot/position_sizing.py
def calculate_position_size(capital, price, capital_pct=5.0, leverage=100, ct_val=0.1):
    margin = capital * capital_pct / 100.0      # 资金的 5% 作为保证金
    position_value = margin * leverage            # 5% * 100倍 = 5倍资金
    eth_amount = position_value / price
    contracts = max(1, round(eth_amount / ct_val))  # OKX 合约面值 = 0.1 ETH
    return contracts * ct_val
```

**示例**（资金=$5000，ETH=$3000）：
- 保证金 = $5000 * 5% = $250
- 仓位价值 = $250 * 100 = $25,000
- ETH 数量 = $25,000 / $3000 = 8.33 ETH
- 合约数 = round(8.33 / 0.1) = 83 张合约
- 最终仓位 = 83 * 0.1 = 8.3 ETH

---

## 订单执行

### 入场订单流程

```
1. 计算仓位大小
2. 以信号价格下限价单
3. 等待 5 秒看是否成交
4. 如果未成交：
   a. 修改订单价格，加价 0.02%
   b. 再等 2 秒
   c. 如果仍未成交 -> 撤单，改用市价单
5. 下止损限价单（stop-limit）
6. 如果止损限价单失败 -> 尝试止损市价单（stop-market）
7. 如果两者都失败 -> 立即紧急平仓
8. 只有在止损单安全挂好后才记录状态
```

### 出场订单流程

```
1. 撤销所有挂单（包括止损单）
2. 以当前价格下限价平仓单（reduce_only=True）
3. 使用相同的超时回退逻辑等待成交
4. 清除状态
```

### 冷却期

出场后等待 **3 根 K 线**（45 分钟）才能再次入场，避免在同一信号上反复开仓。

---

## 风险管理

| 参数 | 值 | 用途 |
|-----------|-------|---------|
| `min_stop_distance_pct` | 0.50% | 止损价距入场价的最大距离 |
| `vol_multiplier` | 0.75 | 成交量最低要求（20日均量的 75%） |
| `candle_strength` | 0.60 | 收盘价必须在 K 线顶部/底部 60% |
| `order_size_eth` | 0.1 | 最小下单量（1 张合约） |
| `exit_mode` | st_flip | Supertrend 方向翻转时出场 |
| `adx_threshold` | 0 | 已禁用（测试发现过度限制交易频率） |
| 冷却期 | 3 根 K 线 | 出场后等待再入场 |
| 杠杆 | 100x | 全仓模式 |
| 单笔保证金 | 5% | 占总资金的比例 |

### 爆仓保护

```python
# 全仓模式爆仓价计算
mmr = 0.005  # 0.5% 维持保证金率
if side == "LONG":
    liq_price = (pos_value - capital) / (pos_size * (1 - mmr))
else:
    liq_price = (pos_value + capital) / (pos_size * (1 + mmr))
```

---

## 配置文件

```yaml
# config/settings.yaml
exchange:
  name: okx
  symbol: ETH/USDT:USDT
  testnet: true              # 模拟盘模式
  timeframe: 15m
  api_key: <OKX_API_KEY>
  secret: <OKX_SECRET>
  passphrase: <OKX_PASSPHRASE>

indicators:
  supertrend:
    atr_period: 8
    atr_multiplier: 4.0
  dema_short:
    length: 144
  dema_long:
    length: 169

risk:
  min_stop_distance_pct: 0.0050
  order_size_eth: 0.1
  vol_multiplier: 0.75
  candle_strength: 0.6
  exit_mode: st_flip
  adx_threshold: 0

runner:
  poll_interval_seconds: 5

logging:
  file: logs/bot.log
  level: INFO
  retention: 7 days
  rotation: 10 MB
```

---

## 回测结果

**测试周期**：1 年 OKX ETH-USDT-SWAP 15 分钟数据
**初始资金**：5,000 USDT
**滑点**：每笔 0.03%
**手续费**：Maker 0.02%，Taker 0.05%

| 指标 | 值 |
|--------|-------|
| **总收益** | +238.4% |
| **最终资金** | $16,920 |
| **最大回撤** | -71.7% |
| **总交易次数** | 336 |
| **日均交易** | 0.92 笔 |
| **胜率** | ~45% |
| **利润因子** | 1.10 |
| **夏普比率** | 0.48 |

### 出场原因分布

| 原因 | 数量 | 说明 |
|--------|-------|-------------|
| ST_FLIP | ~210 | Supertrend 方向翻转 |
| STOP_LOSS | ~126 | 止损价被触发 |

### 优化历史

以下优化方案经过测试后被**否定**：

| 优化方案 | 结果 | 原因 |
|--------------|--------|--------|
| ATR 智能止损 | 收益 -76.9% | 止损过宽，亏损单跑太久 |
| ADX 过滤（阈值=25） | 0.39 笔/天 | 过度限制，低于 1.0 笔/天要求 |
| 自适应 Supertrend | 收益 -45% | 乘数调整反而损害表现 |
| ATR 追踪止损 | 收益 -100% | 被正常价格波动触发 |
| 部分止盈 | 收益 -100% | 保本止损被频繁触发 |
| 多时间框架 1h 过滤 | 收益 +19.8% | 过度限制 |
| 成交量突增确认 | 收益 +8.3% | 无改善 |

**唯一有效的优化**：将止损距离从 0.32% 扩大到 0.50%（收益提升 +255%）。

---

## 文件结构

```
cc_ds_test/
├── main.py                    # 程序入口
├── backtest.py                # 回测引擎
├── optimize_strategy.py       # 参数优化器
├── config/
│   └── settings.yaml          # 配置文件
├── bot/
│   ├── runner.py              # 主循环（轮询 -> 评估 -> 执行）
│   ├── exchange.py            # OKX REST API 客户端
│   ├── strategy.py            # 入场/出场信号逻辑
│   ├── indicators.py          # Supertrend、DEMA、ADX 指标计算
│   ├── executor.py            # 订单执行（限价优先，市价回退）
│   ├── state.py               # JSON 状态持久化
│   ├── position_sizing.py     # 保证金/杠杆仓位计算
│   ├── order_side.py          # OKX 订单方向解析
│   └── logger.py              # Loguru 日志配置
├── data/
│   ├── eth_15m_1year.csv      # 缓存的历史数据
│   └── state.json             # 机器人状态（持仓、止损等）
├── tests/
│   ├── test_verification.py   # 23 个双模型验证测试
│   ├── test_executor.py       # 订单执行测试
│   ├── test_optimizations.py  # ADX、ATR 追踪止损测试
│   ├── test_shared_modules.py # 仓位计算、订单方向测试
│   └── test_desktop_gui.py    # GUI 状态测试
└── logs/
    └── bot.log                # 滚动日志文件
```

---

## 信号流程图

```
+-------------------------------------------------------------+
|                    主循环（每 5 秒轮询）                       |
+-------------------------------------------------------------+
                              |
                              v
                    +-------------------+
                    |  获取 K 线数据     |
                    |  (OKX API)        |
                    +-------------------+
                              |
                              v
                    +-------------------+
                    |  计算指标          |
                    |  (ST, DEMA, ADX)  |
                    +-------------------+
                              |
                              v
                    +-------------------+
                    |  与交易所交叉验证   |
                    +-------------------+
                              |
                    +---------+---------+
                    |                   |
                    v                   v
          +---------------+    +---------------+
          | 无持仓状态     |    | 有持仓状态     |
          |               |    |               |
          +---------------+    +---------------+
                    |                   |
                    v                   v
          +---------------+    +---------------+
          | 检查入场条件   |    | 检查止损触发   |
          |               |    |               |
          +---------------+    +---------------+
                    |                   |
                    v                   v
          +---------------+    +---------------+
          | 隧道突破       |    | ST 方向翻转   |
          | + ST 方向      |    | 出场          |
          | + 成交量       |    +---------------+
          | + K 线强度     |             |
          +---------------+             v
                    |          +---------------+
                    v          | 平仓出场      |
          +---------------+    | (撤止损单,    |
          | 入场开仓       |    |  限价平仓)    |
          | (限价单)       |    +---------------+
          | + 设置止损     |
          +---------------+
```

---

## 运行系统

### 启动机器人（模拟盘）
```bash
python main.py
```

### 启动机器人（干跑模式，不下单）
```bash
python main.py --dry-run
```

### 运行回测
```bash
python backtest.py
```

### 运行测试
```bash
pytest tests/ -v
```

### 运行参数优化
```bash
python optimize_strategy.py
```
