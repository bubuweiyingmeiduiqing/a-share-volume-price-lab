"""Compact mobile view. All data stays on the existing board host."""
from html import escape


def e(x):
    return escape(str(x),quote=True)


def date(x):
    return f"{x[:4]}-{x[4:6]}-{x[6:8]}" if x and len(x)==8 else "暂无记录"


def pct(x):
    return "—" if x is None else f"{x:+.2%}"


def pair(label,value):
    return f'<div class="row"><span>{e(label)}</span><strong>{e(value)}</strong></div>'


def card(title,body):
    return f'<article><h2>{e(title)}</h2>{body}</article>'


def pill(label,good=None):
    tone = "neutral" if good is None else ("ok" if good else "warn")
    return f'<span class="pill {tone}">{e(label)}</span>'


def ledger(m):
    body = '<h2 class="section">部署记录</h2>'
    for stamp,sha,check,param,pool in m["log"]:
        body += (f'<details><summary><code>{e(sha[:7])}</code> {e(stamp[:16].replace("T"," "))}</summary>'
                 + pair("最近校验","一致" if check else "有差异") + pair("参数",param)+pair("股票池",pool)+'</details>')
    if not m["log"]:
        body += '<p>尚未读取到部署清单。</p>'
    body += '<h2 class="section">代码迭代</h2><p>提交日期按北京时间显示。没有部署记录的提交，不能据此认定已上线。</p>'
    body += '<input type="search" aria-label="筛选台账" placeholder="搜索版本、日期或变更内容" id="find"><div id="log">'
    for sha,day,title,parent,stamp in m["releases"]:
        key = "fund" if title.startswith("Mobile equity curves:") else "ops" if title.startswith("Mobile strategy center:") else sha[:7]
        kind,desc,reason = m["notes"].get(key, ("工程",title,"未登记验证目标。"))
        if key=="fund":
            kind,desc,reason="展示","增加双账户资金曲线与深色主题","核对收盘总权益，切换区间不会更改全期指标。"
        note=m.get("assess",{}).get(sha[:7],{})
        if not isinstance(note,dict):
            note={}
        current = sha==m["dc"].get("commit")
        tag = "当前清单" if current else ("有部署记录" if stamp else "仅见提交")
        body += (f'<details><summary><small>{e(day[:10])}　{e(kind)}　{e(sha[:7])}</small>'
                 f'<b>{e(desc)}</b></summary><p>{e(reason)}</p>'+pair("部署证据",tag)
                 +pair("最近部署",stamp[:16].replace("T"," ") if stamp else "—")
                 +pair("父提交",parent or "—")+pair("验证窗口",note.get("window","未登记"))
                 +pair("效果结论",note.get("result","未评估" if kind in ("策略","风控") else "未登记"))+'</details>')
    return body+'</div><p id="empty" hidden>没有匹配的记录。</p>'


def equity_card(name, account, key):
    """Render only dated marks. The first day's opening capital is not a mark."""
    import json
    import math
    from datetime import datetime
    marks = {}
    for row in (account or {}).get("equity_history", []):
        try:
            d = str(row["date"])
            val = float(row["equity"])
            if len(d)==8 and math.isfinite(val):
                datetime.strptime(d,"%Y%m%d")
                marks[d] = val
        except (KeyError, TypeError, ValueError):
            continue
    if not marks:
        return card(name,"<p>尚无收盘权益记录。</p>")
    points = sorted(marks.items())
    initial = float(account.get("initial") or 0)
    peak, dd = initial, 0.
    for _,v in points:
        peak = max(peak,v)
        if peak>0:
            dd = max(dd,1-v/peak)
    last,total = points[-1]
    ret = total/initial-1 if initial>0 else None
    tone = 'gain' if ret and ret>0 else 'loss' if ret and ret<0 else ''
    info = (f'<div class="fund-head"><h2>{e(name)}</h2><small>{len(points)} 个收盘日</small></div>'
            f'<div class="amount">¥{total:,.2f}</div>'
            f'<div class="returns"><span>累计 <b class="{tone}">{pct(ret)}</b></span>'
            f'<span>最大回撤 <b>{dd:.2%}</b></span></div>')
    buttons, panels = [], []
    for n in (0,20,60):
        if n and n>=len(points):
            continue
        rows = points[-n:]
        count = len(rows)
        label = f"近{n}日" if n else "全部"
        buttons.append(f'<button type="button" aria-pressed="{str(not n).lower()}" data-range="{n}">{label}</button>')
        low, high = min(v for _,v in rows),max(v for _,v in rows)
        pad = max((high-low)*.15,abs(high)*.0001,0.01)
        low -= pad
        high += pad
        xy = [(6+254*i/(count-1) if count>1 else 133, 12+134*(high-v)/(high-low))
              for i,(_,v) in enumerate(rows)]
        path = ' '.join(f'{x:.2f},{y:.2f}' for x,y in xy)
        gid = f"fade-{key}-{n}"
        svg = [f'<svg viewBox="0 0 342 174" role="img" aria-label="{e(name)}收盘总权益，单位元" tabindex="0">',
               f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
               '<stop stop-color="currentColor" stop-opacity=".32"/>'
               '<stop offset="1" stop-color="currentColor" stop-opacity=".015"/></linearGradient></defs>']
        for j in range(5):
            y = 12+j*33.5
            value = high-(high-low)*j/4
            tick = f"{value:,.0f}" if high-low>=5 else f"{value:,.2f}"
            svg.append(f'<path d="M6 {y}H262" stroke="var(--line)"/><text x="340" text-anchor="end" y="{y+4}">{tick}</text>')
        for i in sorted({0,(count-1)//2,count-1} if count>=4 else {0,count-1}):
            x = xy[i][0]
            anchor = 'middle' if count==1 or 0<i<count-1 else 'start' if not i else 'end'
            svg.append(f'<path d="M{x} 12V146" stroke="var(--line)"/>'
                       f'<text x="{x}" y="167" text-anchor="{anchor}">{date(rows[i][0])[5:]}</text>')
        if count>1:
            svg.append(f'<polygon points="6,146 {path} 260,146" fill="url(#{gid})"/>'
                       f'<polyline points="{path}" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" fill="none"/>')
        x,y = xy[-1]
        svg.append(f'<path class="cross" d="M{x} 10V146 M6 {y}H260" stroke="currentColor" stroke-dasharray="3 3" opacity=".65"/>'
                   f'<circle cx="{x}" cy="{y}" r="4.5" fill="currentColor" stroke="var(--card)" stroke-width="1.5"/></svg>')
        data = [[date(d),f"¥{v:,.2f}",round(x,2),round(y,2)] for (d,v),(x,y) in zip(rows,xy)]
        panels.append(f'<div class="plot" data-window="{n}" data-points="{e(json.dumps(data,ensure_ascii=False))}"'
                      + (' hidden' if n else '') + '>'+ ''.join(svg)
                      +f'<output>{date(last)}　¥{total:,.2f}</output></div>')
    controls = '<div class="ranges">'+''.join(buttons)+'</div>' if len(buttons)>1 else ''
    hint = "仅有一个收盘日，暂不连线" if len(points)==1 else "滑动查看每日权益"
    return (f'<article class="fund {key}">'+info+''.join(panels)+
            f'<div class="tool"><small>{hint}</small>{controls}</div></article>')


def results(m):
    out = '<h2 class="section">模拟账户 · 资金曲线</h2>'
    out += equity_card("常规量价模拟账户",m["acct"],"regular")
    out += equity_card("Beta 共用账户",(m["book"] or {}).get("account",{}),"beta")
    out += '<p>收盘总权益 = 现金 + 持仓市值。横轴按已有记录排列，不补缺日。切换区间仅改变图表，累计收益与最大回撤始终按全期计算。</p>'
    out+='<h2 class="section">按策略归因</h2><p>B1 与 B2 共用资金，不拆分账户回撤。收益按完整平仓计算，部分卖出合并。</p>'
    for x in m["metrics"]:
        n,filled,miss=x["counts"]
        body=pair("跟踪信号 / 成交 / 未成交",f"{n} / {filled} / {miss}")
        body+=pair("待核实成交",n-filled-miss)+pair("完整平仓",x["closed"])
        body+=pair("胜率","—" if x["win"] is None else f'{x["win"]:.1%}')
        body+=pair("平均盈利率 / 平均亏损率",f'{x["ratio"]:.2f}' if x["ratio"] is not None else "—")
        body+=pair("单笔平均收益",pct(x["mean"]))
        body+='<div class="grid3"><small>信号后</small><small>全部 · 样本</small><small>未成交 · 样本</small>'
        for d,(r,c,u,k) in zip((5,10,20),x["returns"]):
            body+=f'<span>{d} 日</span><b>{pct(r)} · {c}</b><b>{pct(u)} · {k}</b>'
        body+='</div>'
        if x["version"]:
            out+=f'<details><summary>{e(x["version"])}</summary>{body}</details>'
        else:
            out+=card(x["lane"]+" · 全期",body)
    return out+"""<p>新信号从接入日开始记录。常规统计入选候选，B1 / B2 统计确认信号。未成交按次交易日未新建模拟仓位统计，含未下单。未分版历史仅计入平仓。</p>
    <p>后续涨跌按信号日到目标交易日的不复权收盘价计算，不含费用。离池或缺行情的样本可能缺失，有选择偏差。横线表示无可用样本。</p>"""


def overview(m):
    b=m["book"] or {}
    dc=m["dc"]
    sha=dc.get("commit","")
    last=m["acct"].get("last_run")
    day=m["day"]
    r=b.get("research") or {}
    pre=m["plan"].get("for_date")
    target=day if m["job"] in ("close","check") else last
    problems=[]
    if not dc.get("ok"):
        problems.append("部署校验未通过" if dc.get("present") else "缺少部署清单")
    if m["remote"] and sha and m["remote"]!=sha:
        problems.append("部署版本与最近拉取版本不同")
    if not last or last!=target:
        problems.append("常规结算待核实")
    if not b or b.get("date")!=target or not r:
        problems.append(m["error"] or "Beta 结算或研究记录缺失")
    if r.get("errors"):
        problems.append("部分观察行情异常")
    for k,label in (("pre","盘前"),("close","收盘"),("check","体检")):
        event=m["runs"].get(k)
        if event and event[0]==day and not event[2]:
            problems.append(label+"异常")
    if m["job"]=="pre" and pre!=day:
        problems.append("计划未更新")
    if m["job"]=="refresh" and not m["runs"]:
        problems.append("等待首次任务记录")
    if not m["remote"]:
        problems.append("未读取到仓库版本")
    title=f"{len(problems)} 项待核实" if problems else "最近记录一致"
    out=f'<div class="hero"><small>运行快照　/　北京时间</small><h1>{title}</h1>'
    if problems:
        out+='<p>'+e(" · ".join(problems))+'</p>'
    out+=f'<div class="stamp">{e(m["now"])}　·　非实时</div><a class="quick" href="#results">查看账户资金曲线</a></div>'
    out+='<div id="stale" hidden>快照已过期，请刷新并核对任务是否漏跑。</div>'
    jobs=""
    for k,label,clock in (("pre","盘前计划","09:15"),("close","收盘结算","16:20"),("check","运行体检","17:10")):
        rec=m["runs"].get(k)
        state=pill("无记录") if not rec else (pill("完成" if rec[2] else "异常",bool(rec[2])) if rec[0]==day else pill("往日记录"))
        when=rec[1][5:] if rec else "尚未接入"
        jobs+=f'<div class="row"><b>{clock}　{label}<small>{e(when+(" · "+rec[3] if rec and rec[3] else ""))}</small></b>{state}</div>'
    out+=card("任务时间线",jobs+'<small>左侧为计划时间，下方为最近一次记录。</small>')
    out+=card("常规量价",pair("最近结算",date(last))+pair("下次计划",date(pre))
              +pair("扫描 / 候选",str(m["plan"].get("universe","—"))+" / "+str(len(m["plan"].get("candidates",[])) if m["plan"] else "—")))
    for lane,desc in (("B1","超卖反转"),("B2","趋势回踩")):
        body=pair("最近结算",date(b.get("date")))
        if lane in r:
            xs=r[lane]
            nums=[len(xs)]+[sum(bool(i[k]) for i in xs) for k in ("tested","passed","ordered")]
            body+='<div class="funnel">'+''.join(f'<div><b>{v}</b><small>{s}</small></div>' for v,s in zip(nums,("观察","初筛","确认","计划")))+'</div>'
            if xs:
                body+='<details><summary>查看候选与原因</summary>'
                for x in xs:
                    why="、".join(filter(None,x["gaps"]+[x["status"]]))
                    body+=f'<p><b>{e(x["name"])} {e(x["code"])}</b><br>{e(x["metrics"])}<br>{e(why)}</p>'
                body+='</details>'
        else:
            body+='<p>暂无研究记录</p>'
        out+=card(lane+"　"+desc,body)
    out+=card("版本核对",pair("部署清单",sha[:7] or "未读取")+pair("本地 origin/main",m["remote"][:7] or "未知")
              +pair("文件校验","一致" if dc.get("ok") else "待核实")+pair("参数版本",m["param"])+pair("股票池",m["pool"])
              +"<p>远端版本以最近一次拉取为准，未实时查询 GitHub。</p>")
    out+=card("通知回执",pair("PushPlus · 盘前",date(m["push"].get("last_premarket_date")))
              +pair("PushPlus · 收盘",date(m["push"].get("last_close_date")))+pair("Bark · 最近受理",m["bark"])
              +"<p>服务受理不等于手机已读。无触发事件时 Bark 不发送。</p>")
    return out+card("其他任务 · 文件更新时间",pair("Workbench",m["work"])+pair("Price Action",m["pa"])
                    +"<p>只核对快照或账本更新时间，无法据此确认任务成功。</p>")

STYLE = """
*{box-sizing:border-box}
:root{--bg:#0d1017;--card:#171b26;--ink:#f0f3fa;--muted:#a5aec1;--line:#2a3244;--teal:#8ab4ff;--light:#123731;--boc:#a71e32;color-scheme:dark}
@media(prefers-color-scheme:dark){:root{--bg:#0b0e14;--card:#131722}}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums;-webkit-text-size-adjust:100%}
main{max-width:640px;margin:auto;padding:0 15px calc(38px + env(safe-area-inset-bottom));overflow-wrap:anywhere}
header,nav,.row,.funnel{display:flex;align-items:center;justify-content:space-between;gap:8px}
header{padding:calc(14px + env(safe-area-inset-top)) 0 8px;font-size:19px;font-weight:700}
a,button{font:inherit;text-decoration:none;color:var(--teal);border:none;background:none;cursor:pointer;min-height:44px;display:inline-flex;align-items:center;justify-content:center}
header a,header button{font-size:14px;font-weight:500}header a{margin-left:auto}
nav{position:sticky;top:0;z-index:3;background:var(--bg);padding:8px 0 12px;gap:4px}
nav a{flex:1;border-radius:4px;font-weight:600;color:var(--muted)}
nav a[aria-current=true]{background:#1c2436;color:#fff;box-shadow:inset 0 -3px var(--boc)}
article,.hero,details,input,#stale{border-radius:10px;background:var(--card);padding:16px;margin-bottom:12px;border:1px solid var(--line)}
.hero{background:linear-gradient(110deg,#171d2b,#192237);border-left:4px solid var(--boc);padding:16px 16px 4px;color:white}
.hero>*{position:relative;z-index:1}.hero small,.hero p,.stamp{color:#b8c6e1}.stamp{font-size:13px}
h1{font-size:26px;letter-spacing:.02em;margin:6px 0}h2{font-size:17px;margin:0 0 9px}.section{margin:16px 3px 10px}
small,p,span{color:var(--muted)}small{font-size:13px;display:block;font-weight:400}p{font-size:14px;margin:8px 0}
.row{min-height:43px;border-top:1px solid var(--line);padding:8px 0}.row strong{text-align:right;font-weight:550;min-width:0}.row>span:first-child{flex-shrink:0;max-width:52%}
.pill{font-size:13px;padding:4px 10px;border-radius:16px;background:var(--bg)}.ok{background:var(--light);color:#54dbc0}.warn,#stale{color:#ffb09f;background:#42242d}
.funnel{padding:12px 0;margin-top:5px;border-radius:12px;background:var(--bg)}
.funnel div{flex:1;text-align:center}.funnel b{font-size:22px}.funnel div:last-child b,code{color:var(--teal)}
details{padding:8px 14px}summary{cursor:pointer;min-height:44px;padding:10px 22px 10px 0;position:relative;list-style:none}
summary::-webkit-details-marker{display:none}summary:after{content:"＋";position:absolute;right:0;top:10px;color:var(--teal)}details[open]>summary:after{content:"−"}
article details{border:none;margin:6px 0 0;padding:0}article summary{color:var(--teal)}
article details p{padding:8px 0;border-top:1px solid var(--line)}b{font-weight:600}
input{font-size:16px;width:100%;color:var(--ink);padding:12px 15px}
.grid3{display:grid;grid-template-columns:20% 40% 40%;gap:9px 0;font-size:13px;text-align:right;background:var(--bg);padding:12px 8px;border-radius:12px}
.grid3>*:nth-child(3n+1){text-align:left}
@media(max-width:360px){main{padding-inline:10px}article{padding:12px}body{font-size:14px}header{font-size:17px}.grid3,.grid3 small{font-size:12px}}
header:before{content:"";width:6px;height:22px;border-radius:2px;background:var(--boc)}
.fund{--series:#508bff}
.fund.beta{--series:#ff6172}
.fund-head,.returns,.tool,.ranges{display:flex;align-items:center;justify-content:space-between;gap:5px;flex-wrap:wrap}
.fund-head h2{display:flex;align-items:center;gap:8px;margin:0;font-size:16px}
.fund-head h2:before{content:"";width:15px;height:3px;background:var(--series)}
.amount{font-size:clamp(23px,6.9vw,31px);font-weight:620;letter-spacing:-.02em;margin:5px 0 0}
.returns{font-size:13px;margin-bottom:8px}.returns b{color:var(--ink)}.returns .gain{color:#ff6975}.returns .loss{color:#26c6a6}
.plot svg{width:100%;height:auto;display:block;touch-action:pan-y;cursor:crosshair;color:var(--series);user-select:none;-webkit-user-select:none}
.plot text{font:12px -apple-system,sans-serif;fill:var(--muted)}
output{display:block;font-size:14px;padding:7px 0;border-bottom:1px solid var(--line);color:var(--ink)}
.tool{padding-top:6px}.ranges{gap:1px}.ranges button{font-size:13px;min-width:44px;color:var(--muted);padding:0 6px;border-radius:6px}
.ranges button[aria-pressed=true]{color:#fff;background:#263653}
.tool small{font-size:12px}
.quick{width:100%;margin-top:8px;justify-content:space-between;border-top:1px solid var(--line);color:#aec8ff;font-size:14px}
.quick:after{content:"→";font-size:19px}
"""
SCRIPT = """
for(const fund of document.querySelectorAll('.fund')){
 const buttons=fund.querySelectorAll('[data-range]');
 const panels=fund.querySelectorAll('.plot');
 for(const btn of buttons)btn.onclick=()=>{
  for(const b of buttons)b.setAttribute('aria-pressed',String(b===btn));
  for(const p of panels)p.hidden=p.dataset.window!==btn.dataset.range;
 };
 for(const p of panels){
  const pts=JSON.parse(p.dataset.points),svg=p.querySelector('svg');
  let ix=pts.length-1;
  function select(i){
   ix=Math.max(0,Math.min(pts.length-1,i));
   const [day,amount,x,y]=pts[ix];
   const dot=svg.querySelector('circle');
   dot.setAttribute('cx',x);dot.setAttribute('cy',y);
   svg.querySelector('.cross').setAttribute('d','M'+x+' 10V146 M6 '+y+'H260');
   p.querySelector('output').textContent=day+'　'+amount;
  }
  function point(ev){
   const r=svg.getBoundingClientRect();
   if(r.width)select(Math.round(((ev.clientX-r.left)*342/r.width-6)*(pts.length-1)/254));
  }
  svg.onpointerdown=ev=>{if(svg.setPointerCapture)svg.setPointerCapture(ev.pointerId);point(ev)};
  svg.onpointermove=ev=>{if(ev.buttons||ev.pointerType==='mouse')point(ev)};
  svg.onkeydown=ev=>{
   if(['ArrowLeft','ArrowRight'].includes(ev.key)){
    ev.preventDefault();select(ix+(ev.key==='ArrowLeft'?-1:1));
   }
  };
 }
}

const tabs=['status','ledger','results'];
function show(){
 let id=location.hash.slice(1);
 if(!tabs.includes(id))id='status';
 for(const k of tabs){
  document.getElementById(k).hidden=k!==id;
  document.querySelector('a[href="#'+k+'"]').setAttribute('aria-current',String(k===id));
 }
 window.scrollTo(0,0);
}
window.addEventListener('hashchange',show);show();
document.getElementById('find').oninput=function(){
 let n=0;
 for(const item of document.querySelectorAll('#log details')){
  item.hidden=!item.textContent.toLowerCase().includes(this.value.toLowerCase().trim());
  if(!item.hidden)n++;
 }
 document.getElementById('empty').hidden=n>0;
};
document.getElementById('refresh').onclick=()=>{
 const u=new URL(location.href);u.searchParams.set('v',Date.now());location.replace(u);
};
function stale(){
 const time=Date.parse(document.querySelector('main').dataset.time);
 const late=Date.now()-time>=86400000;
 document.getElementById('stale').hidden=!late;
 if(late)document.querySelector('h1').textContent='快照超过 24 小时';
}
stale();setInterval(stale,60000);
"""


def render(m):
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="format-detection" content="telephone=no"><meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex,nofollow"><meta name="apple-mobile-web-app-capable" content="yes">
<meta name="theme-color" content="#131722"><title>策略管理中心</title><style>{STYLE}</style></head><body>
<main data-time="{e(m['now'].replace(' ','T'))}:00+08:00">
<header>策略管理中心<a href="index.html">行情看板</a><button id="refresh">刷新</button></header>
<nav><a href="#status">运行状态</a><a href="#ledger">迭代台账</a><a href="#results">策略效果</a></nav>
<section id="status">{overview(m)}</section><section id="ledger">{ledger(m)}</section>
<section id="results">{results(m)}</section></main><script>{SCRIPT}</script></body></html>"""
