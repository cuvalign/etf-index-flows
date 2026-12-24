#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ETF 指数资金流（申赎口径）自动更新脚本

口径：单日净流入 = Σ(当日份额 − 前日份额) × 当日收盘价
  · 沪市 ETF 份额：上交所官方每日 ETF 规模（万份，可按日期回查）
  · 深市 ETF 份额：深交所官方「ETF规模」日频（万份，可按日期回查）
  · 收盘价：新浪财经日 K
  份额折算按单日变动 >50% 剔除。

用法：
  python3 update.py                # 增量更新到最新交易日
  python3 update.py --backfill 70  # 回补最近 70 个交易日的明细缓存
  python3 update.py --out x.html   # 指定输出文件

依赖：仅标准库（urllib / json / re）
"""
import json, os, re, sys, socket, time, random, argparse, urllib.request
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

# GitHub-hosted runner 无 IPv6 路由，强制 IPv4 避免偶发 [Errno 101] Network is unreachable
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **kw: [x for x in _getaddrinfo(*a, **kw) if x[0] == socket.AF_INET]

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(HERE, 'index.html')
UNIVERSE = os.path.join(HERE, 'universe.json')
CACHE_S = os.path.join(HERE, 'cache_shares.json')
CACHE_P = os.path.join(HERE, 'cache_prices.json')

UA_SINA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://finance.sina.com.cn'}
UA_SSE = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Referer': 'http://www.sse.com.cn/'}
SZSE_URL = ("https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON"
            "&CATALOGID=scsj_fund_jjgm&TABKEY=tab1&jjlb=ETF")
UA_SZSE = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                         '(KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36',
           'Referer': 'https://www.szse.cn/market/fund/volume/etf/index.html'}
SSE_URL = ("http://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"
           "&pageHelp.pageSize=2000&pageHelp.pageNo=1&STAT_DATE=")


def get(url, headers, timeout=40, retry=5):
    err = None
    for i in range(retry):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)\
                .read().decode('utf-8', 'ignore')
        except Exception as e:
            err = e
            time.sleep(1.2 * (i + 1))
    raise RuntimeError(f'fetch failed: {url[:90]} -> {err}')


# ---------------- 数据源 ----------------
def sse_shares(date):
    """上交所全量 ETF 份额（万份） -> {code: vol}"""
    d = json.loads(get(SSE_URL + date, UA_SSE))
    if 'success' in d and str(d['success']).lower() != 'true':
        raise RuntimeError(f"SSE rejected {date}: {d.get('error')}")
    res = d.get('result') or []
    if not res:
        raise RuntimeError(f'SSE empty {date}')
    return {x['SEC_CODE']: float(x['TOT_VOL']) for x in res}


def szse_shares(code, start, end):
    """深交所官方基金规模日频（万份） -> {date: shares}"""
    out = {}
    page = 1
    while True:
        raw = get(f'{SZSE_URL}&txtStart={start}&txtEnd={end}&txtDm={code}'
                  f'&PAGENO={page}&random=0.{random.randint(10**9, 10**10 - 1)}', UA_SZSE)
        blk = json.loads(raw)[0]
        rows = blk.get('data') or []
        for x in rows:
            v = x.get('current_size')
            if x.get('size_date') and v:
                out[x['size_date']] = float(str(v).replace(',', ''))
        if page >= (blk.get('metadata') or {}).get('pagecount', 1) or not rows:
            break
        page += 1
    return out

def sina_px(code, n=40):
    sym = ('sh' if code[0] == '5' else 'sz') + code
    u = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData'
         f'?symbol={sym}&scale=240&ma=no&datalen={n}')
    raw = get(u, UA_SINA, timeout=25)
    raw = re.sub(r'(\w+):', r'"\1":', raw)
    return {str(x['day'])[:10]: float(x['close']) for x in json.loads(raw)}


# ---------------- 主流程 ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--backfill', type=int, default=70, help='回补交易日数（份额缓存）')
    ap.add_argument('--out', default=HTML)
    a = ap.parse_args()

    html = open(os.path.join(HERE, 'index.html'), encoding='utf-8').read()
    uni = json.load(open(UNIVERSE, encoding='utf-8'))
    all_codes = sorted({c for v in uni.values() for c in v})

    # 1) DATA
    i = html.find('var DATA = ')
    k = html.find('{', i)
    depth = 0
    for p in range(k, len(html)):
        if html[p] == '{':
            depth += 1
        elif html[p] == '}':
            depth -= 1
            if depth == 0:
                end = p + 1
                break
    DATA = json.loads(html[k:end])
    dates = DATA['dates']
    last = dates[-1]
    print(f'现有数据截至 {last}，共 {len(dates)} 个交易日')

    # 2) 交易日历（以 510300 日 K 为准，盘中当天可能已出现 -> 由份额可用性过滤）
    cal = sorted(sina_px('510300', 90).keys())
    bench = sorted({d for d in cal[-a.backfill:]
                    if d not in dates or any(x['net'][dates.index(d)] is None for x in DATA['indexes'])})
    if not bench:
        print('没有需要更新的交易日，数据已是最新。')
        return 0
    print(f'待更新 {len(bench)} 个交易日: {bench[0]} ~ {bench[-1]}')

    # 3) 份额缓存（只存 125 只，单位万份）
    cache = json.load(open(CACHE_S, encoding='utf-8')) if os.path.exists(CACHE_S) else {}
    need = [d for d in cal[-a.backfill:] if d not in cache]
    sh_codes = [c for c in all_codes if c[0] == '5']
    sz_codes = [c for c in all_codes if c[0] == '1']

    def fill_day(d):
        try:
            m = sse_shares(d)
            return d, {c: m.get(c) for c in sh_codes if c in m}
        except Exception as e:
            return d, {'__err__': str(e)[:60]}

    todo = [d for d in need if d not in cache]
    if todo:
        print(f'补拉沪市份额 {len(todo)} 天 …')
        with ThreadPoolExecutor(max_workers=4) as ex:
            for d, v in ex.map(fill_day, todo):
                if '__err__' in v:
                    print(f'  {d} 失败：{v["__err__"]}')
                else:
                    cache.setdefault(d, {}).update(v)

    # 深市：深交所官方「ETF规模」日频（只补缺深市份额的交易日）
    sz_need = [d for d in cal[-a.backfill:] if '159915' not in cache.get(d, {})]
    if sz_codes and sz_need:
        start, end = sz_need[0], sz_need[-1]
        keep = set(sz_need)
        print(f'拉取深市 {len(sz_codes)} 只逐日份额（深交所官方 {start} ~ {end}）…')
        def one(c):
            try:
                return c, szse_shares(c, start, end)
            except Exception as e:
                print(f'  {c} 失败：{e}')
                return c, {}
        with ThreadPoolExecutor(max_workers=5) as ex:
            for c, ser in ex.map(one, sz_codes):
                for d, v in ser.items():
                    if d in keep:
                        cache.setdefault(d, {})[c] = v
    json.dump(cache, open(CACHE_S, 'w', encoding='utf-8'))

    # 4) 价格缓存
    pxc = json.load(open(CACHE_P, encoding='utf-8')) if os.path.exists(CACHE_P) else {}
    miss = [c for c in all_codes if bench[-1] not in pxc.get(c, {})]
    if miss:
        print(f'拉取 {len(miss)} 只 ETF 收盘价 …')
        def po(c):
            try:
                return c, sina_px(c, 90)
            except Exception as e:
                return c, {}
        with ThreadPoolExecutor(max_workers=8) as ex:
            for c, ser in ex.map(po, miss):
                pxc.setdefault(c, {}).update(ser)
        json.dump(pxc, open(CACHE_P, 'w', encoding='utf-8'))

    # 5) 计算净流入
    def shares(c, d):
        return cache.get(d, {}).get(c)

    def day_contrib(nm, d, pv):
        out = {}
        for c in uni[nm]:
            s1, s0, p = shares(c, d), shares(c, pv), pxc.get(c, {}).get(d)
            if s1 is None or s0 is None or p is None:
                continue
            if s0 > 0 and abs(s1 / s0 - 1) > 0.5:   # 份额折算剔除
                continue
            out[c] = (s1 - s0) * p / 1e4            # 亿元
        return out

    updated = []
    for d in bench:
        # 该交易日份额是否已公布（沪市看 510300、深市看 159915）
        if not (d in cache and ('510300' in cache[d] and '159915' in cache[d])):
            print(f'  {d} 份额未公布，跳过')
            continue
        pv = dates[dates.index(d) - 1] if d in dates else dates[-1]
        calc = {}
        for nm in uni:
            c = day_contrib(nm, d, pv)
            if c:
                calc[nm] = round(sum(c.values()), 2)
        if not calc:
            print(f'  {d} 无可用数据，跳过')
            continue
        if d not in dates:
            dates.append(d)
            for x in DATA['indexes']:
                x['net'].append(None)
                x['cum'].append(None)
        pos = dates.index(d)
        for nm, v in calc.items():
            idx = next(x for x in DATA['indexes'] if x['name'] == nm)
            idx['net'][pos] = v
            base = idx['cum'][pos - 1] if pos > 0 else 0
            idx['cum'][pos] = round((base or 0) + v, 2)
            updated.append((nm, d, v))

    if not updated:
        print('没有可更新的份额数据（份额尚未发布或已是最新，属正常，等下一班次）')
        return 0

    DATA['dates'] = dates
    n = len(dates)

    # 6) rank / contrib
    for nm in uni:
        idx = next(x for x in DATA['indexes'] if x['name'] == nm)
        nn = [x for x in idx['net'] if x is not None]
        idx['rank'] = {'1d': nn[-1]}
        for kk, win in [('5d', 5), ('20d', 20), ('60d', 60)]:
            idx['rank'][kk] = round(sum(nn[-win:]), 2)
        for key, win in [('5d', 5), ('20d', 20), ('3m', 60)]:
            agg = {}
            for i2 in range(n - 1, max(0, n - 1 - win), -1):
                for c, v in day_contrib(nm, dates[i2], dates[i2 - 1]).items():
                    agg[c] = agg.get(c, 0) + v
            lst = [{'code': c, 'name': uni[nm].get(c, ''), 'value': round(v, 2)} for c, v in agg.items()]
            lst.sort(key=lambda x: -x['value'])
            idx['contrib'][key] = lst
        # 1y/3y/5y 保留原值（历史份额不足，窗口滚动影响可忽略）

    # 7) 渲染卡片 / KPI / 注入
    dots = re.findall(r'<span class="dot" style="background:(#[0-9a-f]{6})"></span>', html)

    def sgn(v):
        if v is None:
            return '--'
        cls = 'pos' if v > 0 else ('neg' if v < 0 else '')
        return f'<span class="{cls}">{("+" if v > 0 else "")}{v:.2f}</span>'

    def sumn(arr, k):
        vals = [x for x in arr[-k:] if x is not None]
        return round(sum(vals), 2) if vals else None

    def spark(cum, pts=60):
        v = [x for x in cum[-pts:] if x is not None]
        if len(v) < 2:
            return ''
        b = v[0]
        loc = [x - b for x in v]
        lo, hi = min(loc), max(loc)
        rng = (hi - lo) or 1
        return ' '.join(f'{90 * i / (len(loc) - 1):.1f},{30 - (x - lo) / rng * 26:.1f}' for i, x in enumerate(loc))

    def streak(net):
        c = 0
        for v in reversed(net):
            if v is None or v <= 0:
                break
            c += 1
        return c

    cards = []
    for k2, s in enumerate(DATA['indexes']):
        net = s['net']
        last_v = [x for x in net if x is not None][-1]
        lastd = [dates[i3] for i3 in range(n) if net[i3] is not None][-1]
        cnt = sum(1 for c in uni[s['name']] if c in cache.get(lastd, {}))
        cards.append(
            f'<button class="icard" data-k="{k2}"><div class="icn"><span class="dot" style="background:{dots[k2]}"></span>{s["name"]}</div>'
            f'<div class="icv">{sgn(last_v)}<em>亿</em></div>'
            f'<div class="icm">3日 {sgn(sumn(net, 3))} · 20日 {sgn(sumn(net, 20))}</div>'
            f'<div class="spark" title="近60个交易日累计净流入走势"><svg viewBox="0 0 90 32" preserveAspectRatio="none">'
            f'<polyline points="{spark(s["cum"])}" fill="none" stroke="currentColor" stroke-width="1.8"/></svg></div>'
            f'<div class="icm">连流入 {streak(net)} 日 · {cnt} 只ETF · <span class="sub">截至 {lastd[5:]}</span></div></button>')
    cards_html = '<div class="cards" id="cards">' + ''.join(cards) + '</div>'
    i4 = html.find('<div class="cards" id="cards">')
    depth, j = 0, i4
    while True:
        if html.startswith('<div', j):
            depth += 1
        if html.startswith('</div>', j):
            depth -= 1
            if depth == 0:
                j += 6
                break
        j += 1
    html = html[:i4] + cards_html + html[j:]

    t1 = round(sum(x for s in DATA['indexes'] if (x := s['net'][-1]) is not None), 2)
    t3 = round(sum(sumn(s['net'], 3) or 0 for s in DATA['indexes']), 2)
    t20 = round(sum(sumn(s['net'], 20) or 0 for s in DATA['indexes']), 2)

    def kpi(lbl, v):
        cls = 'pos' if v > 0 else ('neg' if v < 0 else '')
        return f'{lbl} <b><span class="{cls}">{("+" if v > 0 else "")}{v:.2f}</span></b>'

    for lbl, v in [('今日合计', t1), ('近3日', t3), ('近20日', t20)]:
        html = re.sub(rf'{lbl} <b><span class="[a-z]+">[^<]*</span></b>', kpi(lbl, v), html)

    i5 = html.find('var DATA = ')
    k5 = html.find('{', i5)
    depth = 0
    for p in range(k5, len(html)):
        if html[p] == '{':
            depth += 1
        elif html[p] == '}':
            depth -= 1
            if depth == 0:
                e5 = p + 1
                break
    html = html[:i5] + 'var DATA = ' + json.dumps(DATA, ensure_ascii=False, separators=(',', ':')) + html[e5:]

    open(a.out, 'w', encoding='utf-8').write(html)
    print(f'✓ 已更新至 {dates[-1]}｜今日合计 {t1:+.2f} 亿｜写入 {a.out}（{len(html.encode("utf-8"))/1024:.0f} KB）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
