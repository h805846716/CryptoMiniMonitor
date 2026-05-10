# Windows 加密货币监控小工具

这是一个轻量的 Windows 桌面监控窗口，主体使用 Tkinter 实现，托盘图标依赖 `pystray` 和 `Pillow`。

## 运行

双击 `run.bat`，或在当前目录执行：

```powershell
python crypto_monitor.py
```

开发环境依赖：

```powershell
python -m pip install -r requirements.txt
```

## 添加监控项

- 合约价格：默认选择 `Auto`，直接输入 `0x...`、`$MEGA 0x...`、长 mint 地址，或输入 `ethereum:0x...` 这类 `链ID:合约`。程序会优先走 `DEX` 链上行情，不再默认走 CoinGecko。
- 手动选择 `Binance` / `OKX` 时，如果输入 `$MEGA 0x...`，程序会先用 `$MEGA` 推出 `MEGAUSDT` / `MEGA-USDT` 查询现货；如果没有现货但包含合约，会自动兜底到 DEX 链上行情。
- 永续合约：选择 `Binance Perp` 可直接查 Binance U 本位永续，例如 `BILLUSDT`；选择 `OKX Perp` 可查 OKX 永续，例如 `BILL-USDT-SWAP` 或 `BILLUSDT`。选择普通 `Binance` / `OKX` 时，现货不存在会自动再尝试永续。
- `DEX`：使用公开 DEX 聚合行情按合约查询链上交易池价格，适合没有 CEX 现货的新币、冷门币和 meme 币。
- CoinGecko 指定链：选择 `CoinGecko` 并在右侧选择链 ID，例如 `ethereum`、`binance-smart-chain`、`base`。
- Binance 现货交易对：选择 `Binance`，输入 `BTCUSDT`、`ETHUSDT` 这类交易对。
- OKX 现货交易对：选择 `OKX`，输入 `BTC-USDT`，也可以输入 `BTCUSDT`，程序会自动转成 OKX 格式。
- `Auto` 会按输入自动判断：合约走 DEX，含 `-` 的交易对走 OKX，其余短交易对走 Binance。

最多同时监控 10 个代币。配置会保存到 `%APPDATA%\CryptoMiniMonitor\config.json`。

## 使用方式

1. 添加要监控的代币或交易对。
2. 添加后程序会立刻试取一次价格；如果仍显示 `--` 且状态是 `等待启动`，说明还没有进入持续监控。
3. 设置 `刷新` 秒数，点击 `启动`。Binance/OKX 可以按 1 秒刷新；CoinGecko 会自动节流，避免连续触发 429。
4. 窗口变为半透明、置顶、锁定不可拖动；每个监控项右侧显示价格和 24h 涨跌幅，下方显示面积走势图和右侧价格轴。
5. 未锁定时列表可滚动，代币名称输入框可直接改名，回车或失焦后保存。
6. 锁定前可以调整透明度，并点击 `黑`/`白` 按钮切换模式；点击 `启动` 后按当前透明度显示，解锁后恢复不透明。
7. 点击 `启动` 后窗口会切换为锁定小窗并继续显示在桌面上，同时隐藏任务栏按钮，只保留右下角托盘图标；托盘菜单可 `显示`、`解锁` 或 `退出`。
8. 锁定后窗口会切换成 300px 宽的紧凑竖向列表，只显示名称、价格和涨跌幅；名称超过 10 个字符会用 `...` 省略。
9. 如果未锁定窗口靠近屏幕右侧或底部，点击 `启动` 后的小窗口会保留相同贴边位置。
10. 点击右上角 `解锁` 后，监控暂停，窗口恢复可移动，也可以删除或编辑监控项。

## API

- Binance：公开现货 24h ticker；Binance Perp：公开 U 本位永续 24h ticker。
- OKX：公开 market ticker；OKX Perp：公开 SWAP ticker。
- DEX：公开 DEX 聚合行情，按合约查询链上交易池价格。
- CoinGecko：公开 token price by contract address，保留为手动指定数据源。

CoinGecko 免费 API 有缓存和频率限制。程序会对 CoinGecko 合约价格做本地节流：无 Key 时按约 60 秒刷新，设置 `COINGECKO_PRO_API_KEY` 后按约 20 秒刷新。无 Key 时 CoinGecko 当前只允许一次请求查 1 个合约；设置 `COINGECKO_API_KEY` 或 `COINGECKO_PRO_API_KEY` 后，程序会尽量按链合并请求。
