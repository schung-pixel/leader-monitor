import requests, re, pandas as pd, time
from concurrent.futures import ThreadPoolExecutor
H={'User-Agent':'Mozilla/5.0'}
m=pd.read_csv('/home/claude/leader-monitor/data/daily/20261209/stocks.csv.gz',dtype={'code':str})[['code','name','mkt','mcap','ind']]
def get(sym,n=1050):
    for i in range(3):
        try:
            t=requests.get('https://fchart.stock.naver.com/sise.nhn',params={'symbol':sym,'timeframe':'day','count':n,'requestType':0},headers=H,timeout=20).text
            d=re.findall(r'data="([^"]+)"',t)
            df=pd.DataFrame([x.split('|') for x in d],columns=['date','o','h','l','c','v'])
            for k in 'ohlcv': df[k]=pd.to_numeric(df[k],errors='coerce')
            return sym,df
        except Exception: time.sleep(2)
    return sym,None
syms=list(m.code)+['KOSPI','KOSDAQ']
with ThreadPoolExecutor(8) as ex: res=dict(ex.map(get,syms))
pd.to_pickle({'meta':m,'bars':res},'hist.pkl')
ok=[k for k,v in res.items() if v is not None and len(v)]
print(len(ok),'개 수집; KOSPI 기간',res['KOSPI'].date.min(),res['KOSPI'].date.max(), '길이 분포', pd.Series([len(res[k]) for k in ok]).describe()[['min','50%','max']].to_dict())
