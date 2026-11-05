"""Runs inside the pinned Redash server; configure only its local MarketPulse organization."""
import json
import os
from pathlib import Path
from time import monotonic, sleep

import requests
from redash import models
from redash.handlers.setup import create_org
from redash.wsgi import app

HERE = Path('/opt/marketpulse')
EMAIL = 'portfolio@marketpulse.test'
SITE = 'http://127.0.0.1:5000'
SOURCE = 'MarketPulse · недельный каталог'
TITLE = 'MarketPulse · Охват доступными заменами'
api = requests.Session()


def call(path, data=None):
    response = api.request('GET' if data is None else 'POST', SITE+'/api/'+path, json=data, timeout=40)
    if not response.ok:
        raise RuntimeError(f'Redash {path.split("?")[0]}: HTTP {response.status_code} {response.text[:500]}')
    return response.json()


def save_query(source_id, name, filename, parameters):
    existing = models.Query.query.filter_by(org_id=org_id,name=name,is_archived=False).one_or_none()
    payload = dict(name=name,query=(HERE/filename).read_text(),data_source_id=source_id,
                   options={'parameters':parameters},description='MarketPulse · исторические данные Retailrocket')
    if not existing:
        query_id = call('queries',payload)['id']
    else:
        query_id = existing.id
    return call(f'queries/{query_id}',dict(**payload,is_draft=False))['id']


def execute(query_id, params):
    result = call(f'queries/{query_id}/results',dict(parameters=params,max_age=0))
    if 'query_result' in result:
        return result['query_result']['data']['rows']
    deadline = monotonic()+90
    job = result['job']
    while job['status'] in (1,2) and monotonic()<deadline:
        sleep(.25)
        job = call(f"jobs/{job['id']}")['job']
    if job['status']!=3:
        raise RuntimeError(f"Redash query {query_id}: {job.get('error') or 'queue timeout'}")
    return call(f"query_results/{job['query_result_id']}")['query_result']['data']['rows']


def configure():
    source = next((x for x in call('data_sources') if x['name']==SOURCE),None)
    if not source:
        source = call('data_sources',dict(name=SOURCE,type='sqlite',options={'dbpath':'/data/marketpulse/weekly.sqlite'}))
    lookup = save_query(source['id'],'MarketPulse · выбор категории','categories.sql',[])
    categories = execute(lookup,{})
    parameters = [dict(name='category',title='Категория',type='query',value='ALL',queryId=lookup),
                  dict(name='freshness',title='Наличие не старше, суток',
                       type='enum',value='7',enumOptions='0\n1\n7\n30')]
    qid = save_query(source['id'],'MarketPulse · охват по неделям','coverage.sql',parameters)
    dash = models.Dashboard.query.filter_by(org_id=org_id,name=TITLE,is_archived=False).one_or_none()
    did = dash.id if dash else call('dashboards',{'name':TITLE})['id']
    chart = dict(globalSeriesType='line',columnMapping={'Неделя':'x','Одна и более, %':'y','Три и более, %':'y'},
                 xAxis={'type':'datetime','title':{'text':'Неделя входа, UTC'}},
                 yAxis=[dict(type='linear',rangeMin=0,rangeMax=100,title={'text':'Доля посетителей, %'})],
                 legend={'enabled':True},seriesOptions={})
    table_columns = ['Неделя','Входы','С одной и более','С тремя и более','Одна и более, %','Три и более, %']
    columns = [dict(name=col,title=col,visible=i in (0,1,3,5),order=i,
                    displayAs='datetime' if i==0 else 'number',dateTimeFormat='YYYY-MM-DD',
                    numberFormat='0,0' if i<4 else '0.00') for i,col in enumerate(table_columns)]
    sid = save_query(source['id'],'MarketPulse · выбранная аудитория','summary.sql',parameters)
    totals = [dict(name=c,title=c,visible=True,order=i,displayAs='number',numberFormat='0.00' if i==3 else '0,0')
              for i,c in enumerate(['Входы','С одной и более','С тремя и более','Охват, %'])]
    layout = []
    widgets = [(sid,'TABLE','Охват за весь период',{'columns':totals},0,4,0,12),
               (qid,'CHART','Доля посетителей по неделям',chart,4,9,0,6),
               (qid,'TABLE','Количество входов и замен',{'itemsPerPage':20,'columns':columns},4,9,6,6)]
    for widget_query,kind,name,options,row,height,col,width in widgets:
        existing = next((v for v in call(f'queries/{widget_query}')['visualizations'] if v['type']==kind),None)
        data = dict(type=kind,name=name,options=options,description='Первый просмотр недоступного товара. Числитель и знаменатель суммируются внутри выбранного среза.')
        vis = call(f"visualizations/{existing['id']}",data) if existing else call('visualizations',dict(**data,query_id=widget_query))
        mappings = {p['name']:dict(name=p['name'],type='dashboard-level',mapTo=p['name']) for p in parameters}
        widget_options = dict(position=dict(col=col,row=row,sizeX=width,sizeY=height,autoHeight=False),parameterMappings=mappings)
        widget = models.Widget.query.filter_by(dashboard_id=did,visualization_id=vis['id']).one_or_none()
        if widget:
            wid = call(f'widgets/{widget.id}',dict(options=widget_options,text=None))['id']
        else:
            wid = call('widgets',dict(dashboard_id=did,visualization_id=vis['id'],width=1,
                                      options=widget_options,text=None))['id']
        layout.append([wid])
    call(f'dashboards/{did}',dict(is_draft=False,layout=[layout[0],layout[1]+layout[2]]))
    dash_def = call(f'dashboards/{did}')
    token_path = dash_def.get('public_url') or call(f'dashboards/{did}/share',{})['public_url']
    samples = []
    # Execute via Redash's real queue. The launcher compares each result with the source Parquet.
    category = next(x['value'] for x in categories if x['value'] not in ('ALL','UNKNOWN'))
    for cat,age in [(category,'7'),(category,'1'),('UNKNOWN','7'),('ALL','7')]:
        rows = execute(qid,{'category':cat,'freshness':age})
        totals_row, = execute(sid,{'category':cat,'freshness':age})
        samples.append(dict(category=cat,age=int(age),rows=rows,total=totals_row))
    return dict(path='/public/dashboards/'+token_path.rstrip('/').split('/')[-1],
                dashboard_id=did,query_id=qid,source_id=source['id'],checks=samples)


with app.app_context():
    org = models.Organization.query.filter_by(slug='default').one_or_none()
    if org is None:
        org,user = create_org('MarketPulse','MarketPulse Local',EMAIL,os.environ['MP_DEMO_PASSWORD'])
    else:
        user = models.User.query.filter_by(org_id=org.id,email=EMAIL).one_or_none()
        if org.name!='MarketPulse' or user is None:
            raise RuntimeError('This installer only manages its own local MarketPulse instance')
    org_id = org.id
    api.headers['Authorization'] = 'Key '+user.api_key
    result = configure()
    print(json.dumps(result,ensure_ascii=False))
