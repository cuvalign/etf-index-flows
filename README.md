# ETF 指数资金流（申赎口径）

跟踪 8 个指数、125 只 ETF 的**一级市场申赎资金**，单文件静态页面，无后端依赖。

## 口径

```
单日净流入 = Σ (当日份额 − 前日份额) × 当日收盘价
```

| 数据 | 来源 | 特点 |
|---|---|---|
| 沪市 ETF 份额 | 上交所官方「每日 ETF 规模」（万份） | 可按日期回查历史 |
| 深市 ETF 份额 | 暂不统计：etf.run 详情页已下线，深交所官方接口在 GitHub Actions 出口不可达 | 创业板指暂无新增数据；恢复逻辑见 `update.py` 的 `szse_shares()` |
| 收盘价 | 新浪财经日 K | — |

- 交易所**次日 09:30 前**公布前一日份额，所以当天数据要等下一个交易日早上
- 份额折算按「单日变动 >50%」剔除
- 净流入反映一级市场申赎，**不等于**二级市场主力买卖

## 用法

```bash
python3 update.py                 # 增量更新到最新交易日
python3 update.py --backfill 70   # 重建最近 70 个交易日的份额缓存
python3 update.py --out index.html
```

脚本只依赖 Python 标准库。首次运行约 10 秒（拉 70 天交易所数据 + 125 只收盘价），之后每天约 5 秒。

产物 `index.html` 即完整页面（数据内联，可直接双击打开或托管）。

## 每天自动更新

### 方案 A：GitHub Pages（全自动，推荐）

1. 新建仓库，把本目录全部推送上去
2. 仓库 Settings → Pages → Source 选 `Deploy from a branch`，分支 `main`、目录 `/ (root)`
3. `.github/workflows/daily.yml` 会每工作日 09:50（北京时间）自动跑 `update.py` 并提交
4. 页面地址：`https://<用户名>.github.io/<仓库名>/`

> 私有仓库要用 Pages 需 GitHub Pro；公开仓库免费。页面本身不含任何账户信息。

### 方案 B：本地定时

Windows 任务计划程序，每个工作日 09:50 执行：

```
python D:\path\to\update.py --out D:\path\to\index.html
```

再把 `index.html` 同步到你的 web 目录 / 网盘。

## 文件

| 文件 | 说明 |
|---|---|
| `update.py` | 更新脚本（抓数据 → 重算 → 重渲染） |
| `universe.json` | 8 个指数 → 125 只 ETF 的映射 |
| `index.html` | 产物页面 |
| `cache_shares.json` | 份额缓存（滚动保留，自动维护） |
| `cache_prices.json` | 收盘价缓存 |
| `.github/workflows/daily.yml` | 每工作日自动跑 |

## 已知边界

- 只算空间/资金，不做预测；不构成投资建议
- `contrib` 的近一年/近三年/近五年保留历史累计口径（逐日明细不足，窗口滚动 1 天的影响 <1%），近 5 日 / 20 日 / 三月按最新数据重算
- 某只 ETF 新上市不足窗口期时，其区间贡献会自动从有数据那天起算
