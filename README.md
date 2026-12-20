# Crypto Mini Monitor

[![Windows checks](https://github.com/h805846716/CryptoMiniMonitor/actions/workflows/windows.yml/badge.svg)](https://github.com/h805846716/CryptoMiniMonitor/actions/workflows/windows.yml) · [Windows x64 下载](https://github.com/h805846716/CryptoMiniMonitor/releases/latest) · [English](#english) · [更新日志](CHANGELOG.md) · [MIT](LICENSE)

把最多 10 个交易对或链上代币放在一个 Windows 桌面小窗里。选好数据源，设定价格上下限，再点击「启动」即可置顶监控。无需连接钱包，程序不执行交易。

![Windows 上的双行情预览，展示预警入口与区间走势。使用模拟数据。](docs/preview.png)

## 快速上手

1. 在 [Releases](https://github.com/h805846716/CryptoMiniMonitor/releases/latest) 下载 `CryptoMiniMonitor_visible_tray.exe`，或解压便携包后运行其中的同名文件。升级前先退出旧版。
2. 选择 `Auto`，输入 `BTCUSDT` 或 `ETH-USDT` 并点击「添加」。此时仅预览一次。
3. 点击每行的「预警」设置下限、上限或两者。单位与所选交易对一致。留空关闭对应方向的预警。
4. 点击「启动」。第一次有效报价若已触及阈值会提醒一次。持续超限不会重复提醒，离开该区间后再次触及才会重发。点击「解锁」暂停监控并编辑列表。

通知通过系统托盘发出，可能被 Windows 通知设置拦截。软件关闭、电脑休眠或网络中断时，提醒可能延迟或缺失。

## 行情有效性

- 请求失败时保留上次成功的时间和价格，显示「已过期」。尚无成功报价时显示「重试中」。监控时按刷新周期重试，连续失败会逐步延长最短重试间隔，最多 60 秒。
- 普通行情超过 30 秒或 3 个刷新周期中较长者会标记过期。CoinGecko 的最低时限为 180 秒。过期报价不触发预警。
- 行内百分比为数据源返回的 24 小时涨跌幅。图内「区间变化」只比较最近最多 72 次采样的首尾报价。

## 迁移配置

未锁定时点击「导出」将列表、别名、预警和界面设置保存为 JSON。导入会校验内容，确认后替换当前设置，建议先导出备份。导出文件含自选列表，请谨慎分享。程序不导出环境变量中的 API Key 或历史价格。

## 从源码运行

建议使用 Windows x64 和 Python 3.13，安装时包含 Tcl/Tk。下载源码并在项目目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python crypto_monitor.py
```

测试和打包可在同一环境中完成。

```powershell
python -m unittest discover -v
python -m pip install "pyinstaller>=6.13,<7"
.\build_exe.bat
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

## English

Crypto Mini Monitor is an always-on-top Windows widget for up to ten markets. It reads public quotes from Binance, OKX, DEX Screener and CoinGecko. The interface is in Chinese.

1. Download the portable executable from [Releases](https://github.com/h805846716/CryptoMiniMonitor/releases/latest). Start with `Auto`, enter a pair such as `BTCUSDT`, then click **添加** (Add).
2. Choose **预警** (Alerts) to set a lower or upper limit. Blank fields disable that direction. Click **启动** (Start) to monitor and **解锁** (Unlock) to pause.
3. The first fresh quote at or beyond a limit triggers a tray notification. It re-arms after the price leaves that zone. **已过期** means stale data. Stale quotes never trigger alerts.
4. Use **导出** (Export) to back up settings and **导入** (Import) to restore them. Backups include your watchlist and limits. API keys stay in environment variables.

For a bug report, please include the application version, Windows version, data source, and steps to reproduce. Remove keys and private watchlist entries from screenshots before opening an [issue](https://github.com/h805846716/CryptoMiniMonitor/issues).
