"""Separate end-of-day notifications. No account reads, order creation or fills."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
import urllib.request

import quality7_feed as feed
from quality7_signals import codes, names, titles, evaluate

CAP = dict(zip(codes, [15,20,15,20,15,20,20]))


def message(code, row, source):
    if row['down']:
        labels = '、'.join(f'{p:02d} {titles[p]}' for p in row['down'])
        return '减仓研究', (labels+'。仅复核浮动仓；模拟减 25%，至少保留首笔。'
                        '尚未证实减仓有增益，不代表卖出指令。')
    if row['b1']:
        group = ' 金融合计加仓上限 40%。' if code in codes[:3] else ''
        return 'B1 低位积累', ('J 与 WR 同步超卖后首次回升并收复前高（昨日最高）。'
            f'模拟每次 {2 if code in feed.ETF else 3}%，单票加仓上限 {CAP[code]}%。'+group)
    if row['b2']:
        return 'B2 仅观察', (f"放量突破后首次缩量回踩 MA5，池内 RPS20 {row['rank']:.1f}。"
                         '暂不作为加仓指令。')
    return None


def collect(day):
    frames, providers, events, errors = {}, {}, [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {}
        for c in codes:
            jobs[pool.submit(feed.history, c, day)] = ('行情', c)
            if c not in feed.ETF:
                jobs[pool.submit(feed.earnings, c, day)] = ('财报', c)
        for fund in (True, False):
            members = [c for c in codes if (c in feed.ETF)==fund]
            try:
                catalog = feed.directory(fund)
            except Exception:
                catalog = {}
            for c in members:
                if c not in catalog:
                    errors.append('公告目录/'+c)
                    continue
                jobs[pool.submit(feed.announcements,c,catalog[c],day)] = ('公告',c)
        for future in as_completed(jobs):
            kind,c = jobs[future]
            try:
                response = future.result()
                if kind=='行情':
                    frames[c], providers[c] = response
                else:
                    for ident,reason in response:
                        events.append((f'{kind}/{c}/{ident}', c, '底仓退出复核',
                            reason+'。核对正式披露及长期持有逻辑，风险标题可能涉及澄清或子公司。不会自动清仓。'))
            except Exception as exc:
                errors.append(kind+'/'+c+'/'+type(exc).__name__)
    # Unknown is distinct from a completed negative screen.
    unknown = {err.split('/')[1] for err in errors}
    risk = {v[1] for v in events}
    for c,row in evaluate(frames).items():
        hit = message(c,row,providers[c])
        if hit:
            label,reason = hit
            if c in risk | unknown and not row['down']:
                continue
            events.append((f'行情/{c}/{day}',c,label,reason+' 数据源为'+providers[c]+'。'))
    return sorted(events),sorted(errors),providers


def deliver(token,title,text):
    from push import PUSH_API
    payload = json.dumps(dict(token=token,title=title,content=text,template='markdown')).encode()
    req = urllib.request.Request(PUSH_API, data=payload, headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req, timeout=8) as resp:
        result = json.load(resp)
    if str(result.get('code')) != '200':
        raise ValueError('PushPlus did not accept')
    return str(result.get('data') or '')[:120]


def store(path,obj):
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8') as f:
        json.dump(obj,f,ensure_ascii=False,indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)


def scan(state,day,tokens,retry=False):
    state=Path(state)/'quality7'
    state.mkdir(parents=True,exist_ok=True)
    with (state/'scan.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        path=state/'events.json'
        book=json.loads(path.read_text('utf-8')) if path.exists() else {'accepted':{},'pending':{}}
        book['pending']={k:v for k,v in book['pending'].items() if v['date']==str(day)}
        events,errors,sources=collect(day)
        # Never recycle a cached buy on a later failed or changed assessment.
        current = {key for key, *_ in events}
        for key in list(book['pending']):
            if key.startswith('行情/') and key not in current:
                del book['pending'][key]
        if errors:
            events.append((f'健康/{day}', '', '数据不完整',
                '未完成检查：'+'、'.join(errors)+'。涉缺失标的暂停 B1/B2，缺日线暂停全池 B2。'))
        book['last']={'date':str(day),'time':datetime.now(feed.CN).isoformat(),
                      'sources':sources,'errors':errors,'signals':[e[0] for e in events]}
        for key,code,label,reason in events:
            symbol=f'{names[code]} {code}' if code else '七标的'
            title=f'[七标的] {symbol} · {label}'
            text=f'**{symbol}　{label}**\n\n{day} 收盘后监控\n\n{reason}\n\n独立提醒，未读取个人持仓，不执行交易。'
            if code and label=='底仓退出复核':
                book['pending'].pop(f'行情/{code}/{day}',None)
            book['pending'][key]=dict(date=str(day),title=title,text=text)
        store(path,book)
        sent=0
        for key,item in list(book['pending'].items()):
            complete=bool(tokens)
            for token in dict.fromkeys(tokens):
                dest=hashlib.sha256(token.encode()).hexdigest()[:16]
                marker=key+'/'+dest
                if marker in book['accepted']:
                    continue
                try:
                    serial=deliver(token,item['title'],item['text'])
                except Exception as exc:
                    complete=False
                    print('[quality7] send failed',key,type(exc).__name__)
                    continue
                book['accepted'][marker]={'date':str(day),'receipt':serial}
                store(path,book)
                sent+=1
            if complete:
                del book['pending'][key]
        store(path,book)
        print('[quality7]',day,'feeds',len(sources),'issues',errors,'accepted',sent,'pending',len(book['pending']))


def scheduled(params,state_dir,retry=False):
    import data
    import push
    now=datetime.now(feed.CN)
    day=now.date()
    if (os.environ.get('QUALITY7_DISABLED')=='1' or now.weekday()>=5
            or (now.hour,now.minute)<(15,10) or not params.rt('push','enabled',default=True)):
        return
    calendar=data.trade_dates()
    if day.strftime('%Y%m%d') not in calendar:
        print('[quality7] no confirmed session',day)
        return
    override=os.environ.get('QUALITY7_PUSHPLUS_TOKEN','').strip()
    tokens=[override] if override else push.load_tokens(params)
    if not tokens:
        print('[quality7] PushPlus unconfigured')
    scan(state_dir,day,tokens,retry)
