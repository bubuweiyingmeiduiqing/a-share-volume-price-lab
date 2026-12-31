"""Public daily bars, earnings and official disclosure titles. No account access."""
from datetime import datetime, timedelta, timezone
import math
import re
import pandas as pd
import numpy as np
import requests
from quality7_signals import codes

CN = timezone(timedelta(hours=8))
INFO = 'https://www.cninfo.com.cn'
ETF = set(codes[-2:])


def request(url, data=None, **params):
    r = requests.request('POST' if data is not None else 'GET', url, params=params,
                         data=data, timeout=(3, 7), headers={'User-Agent': 'Mozilla/5.0',
                         'Referer': INFO + '/' if 'cninfo' in url else 'https://quote.eastmoney.com/'})
    r.raise_for_status()
    return r.json()


def bars(rows, day):
    d = pd.DataFrame([r[:6] for r in rows], columns=['date','open','close','high','low','volume'])
    d.index = pd.to_datetime(d.pop('date'), format='%Y-%m-%d')
    d = d.astype(float).sort_index().tail(210)
    if (len(d) < 120 or not d.index.is_unique or d.index[-1].date() != day
            or not np.isfinite(d.values).all() or (d <= 0).any().any()
            or (d.high < d[['open','close','low']].max(axis=1)).any()
            or (d.low > d[['open','close']].min(axis=1)).any()
            or d.close.pct_change().abs().max() > .225):
        raise ValueError('invalid or stale daily feed')
    return d


def history(code, day):
    from market_source import adjusted
    backup, name = reference(code, day)
    main = adjusted(code, day, backup, code in ETF)
    if main is None:
        return backup, name
    return main, ("同花顺ETF前复权" if code in ETF else "同花顺后复权") + "，复核 " + name


def reference(code, day):
    sh = code[0] in '56'
    try:
        r = request('https://push2his.eastmoney.com/api/qt/stock/kline/get',
                    secid=('1.' if sh else '0.') + code, klt=101, fqt=2,
                    beg='20000101',end=day.strftime('%Y%m%d'),lmt=230,
                    fields1='f1,f2,f3,f4,f5,f6',fields2='f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61')
        if r['data']['code'] != code:
            raise ValueError('wrong code')
        return bars([k.split(',') for k in r['data']['klines']], day), '东方财富后复权'
    except Exception:
        symbol = ('sh' if sh else 'sz') + code
        row = request('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',
                      param=f'{symbol},day,,{day.isoformat()},230,hfq')['data'][symbol]
        return bars(row['hfqday'], day), '腾讯后复权'


def earnings(code, day):
    r = request('https://datacenter-web.eastmoney.com/api/data/v1/get',
                reportName='RPT_LICO_FN_CPD',columns='ALL',pageNumber=1,pageSize=12,
                sortColumns='REPORTDATE',sortTypes='-1',filter=f'(SECURITY_CODE="{code}")')
    return profit_risk(code, r['result']['data'], day)


def profit_risk(code, rows, day):
    values = {}
    for row in rows:
        if row['SECURITY_CODE'] != code:
            raise ValueError('wrong security')
        end = pd.Timestamp(row['REPORTDATE']).date()
        disclosed = row.get('NOTICE_DATE') or row.get('UPDATE_DATE')
        if not disclosed or pd.Timestamp(disclosed).date() > day or end > day:
            continue
        v = float(row['PARENT_NETPROFIT'])
        if not math.isfinite(v):
            raise ValueError('invalid profit')
        values[pd.Period(end, freq='Q')] = v
    if not values or (day-max(values).end_time.date()).days > 210:
        raise ValueError('stale financials')
    latest = max(values)
    current = values[latest]
    if current < 0:
        return [(str(latest), f'{latest} 年内累计归母净利润为负（{current/1e8:.2f} 亿元）')]
    if not {latest-1, latest-4, latest-5} <= values.keys():
        raise ValueError('incomplete reporting history')
    declines = []
    for q in [latest-1, latest]:
        if values[q-4] <= 0:
            return []
        declines.append(values[q]/values[q-4]-1)
    if max(declines) <= -.30 + 1e-10:
        return [(str(latest), f'截至 {latest} 连续两期累计归母净利润同比 {declines[0]:.1%}、{declines[1]:.1%}')]
    return []


def directory(fund):
    name = 'fund_stock' if fund else 'szse_stock'
    records = request(f'{INFO}/new/data/{name}.json')['stockList']
    return {str(x['code']): str(x['orgId']) for x in records if x.get('orgId')}


def risks(code, items, day):
    terms = ('基金合同终止|终止基金合同|终止上市|清算报告|清盘|更换标的指数|变更标的指数|变更跟踪指数'
             if code in ETF else
             '退市风险|终止上市|立案调查|被立案|重大违法|财务造假|无法表示意见|否定意见|非标准审计意见|破产重整|被实施其他风险警示')
    result = []
    for x in items:
        if str(x['secCode']) != code:
            continue
        title = re.sub(r'<[^>]*>|[\r\n\[\]*`]', '', x['announcementTitle'])[:180]
        dt = datetime.fromtimestamp(float(x['announcementTime'])/1000, CN).date()
        ident = str(x['announcementId'])
        if not 0 <= (day-dt).days <= 7 or not re.search(terms,title):
            continue
        if not ident.isdigit():
            raise ValueError('invalid disclosure id')
        url = f'{INFO}/new/disclosure/detail?stockCode={code}&announcementId={ident}'
        result.append((ident, f'{dt} [巨潮公告原文]({url})　{title}'))
    return result


def announcements(code, org, day):
    items = []
    for page in range(1,6):
        result = request(INFO+'/new/hisAnnouncement/query',data=dict(
            pageNum=page,pageSize=30,column='fund' if code in ETF else 'szse',
            tabName='fulltext',plate='',stock=code+','+org,searchkey='',secid='',
            category='',trade='',seDate=f'{day-timedelta(days=7)}~{day}',
            sortName='',sortType='',isHLtitle='true'))
        if 'announcements' not in result or (not result['announcements'] and result.get('totalAnnouncement',0)):
            raise ValueError('disclosure response invalid')
        page_rows = result['announcements'] or []
        if not page_rows and result.get('totalAnnouncement') != 0:
            raise ValueError('unknown disclosure coverage')
        if any(str(row.get('secCode')) != code for row in page_rows):
            raise ValueError('wrong disclosure issuer')
        items.extend(page_rows)
        if not result.get('hasMore'):
            if result.get('totalAnnouncement', len(items)) != len(items):
                raise ValueError('incomplete disclosure coverage')
            return risks(code, items, day)
    raise ValueError('incomplete announcement pages')
