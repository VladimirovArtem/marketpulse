#!/usr/bin/env python3
"""Run locally with python tracking_lab/server.py; no Retailrocket DB required."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit

from lab import (DAY, HERE, SOURCE_ITEM, START, connect, emit, example_visitors,
                 initialize, replay, snapshot, verify)

ASSETS = {'/':('index.html','text/html'), '/app.js':('app.js','text/javascript'), '/lab.css':('lab.css','text/css')}


class Handler(BaseHTTPRequestHandler):
    def send(self, status, data, mime='application/json'):
        body = data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ASSETS:
            file,mime = ASSETS[url.path]
            self.send(200,(HERE/'web'/file).read_bytes(),mime)
        elif url.path=='/api/profiles':
            self.send(200,{arm:v[0] for arm,v in example_visitors(1).items()})
        elif url.path=='/api/audit':
            run = parse_qs(url.query).get('run',['manual'])[0]
            if run not in ('manual','faults','clean'):
                return self.send(400,{'error':'Неизвестный журнал'})
            now = time.time_ns()//1_000_000 if run=='manual' else START+8*DAY
            with closing(connect(self.server.db_path)) as db:
                db.execute('BEGIN')
                self.send(200,snapshot(db,run,now))
        else:
            self.send(404,{'error':'Нет такого ресурса'})

    def do_POST(self):
        if self.path not in ('/api/entry','/api/event','/api/replay'):
            return self.send(404,{'error':'Нет такого действия'})
        origin = self.headers.get('Origin')
        if origin and origin != f'http://{self.headers.get("Host")}':
            return self.send(403,{'error':'Используйте локальную страницу стенда'})
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0<size<=8192 or self.headers.get_content_type()!='application/json':
                raise ValueError('Ожидается небольшой объект JSON')
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload,dict):
                raise ValueError('Ожидается объект JSON')
            with closing(connect(self.server.db_path)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                if self.path=='/api/replay':
                    result = replay(db)
                    verify(result)
                    response = {'verified':True}
                else:
                    visitor = token(payload.get('visitor'))
                    now = time.time_ns()//1_000_000
                    if self.path=='/api/entry':
                        key = emit(db,'manual',visitor,'assignment',visitor,SOURCE_ITEM,now)
                    else:
                        kind = payload.get('kind')
                        if kind not in ('impression','click','order'):
                            raise ValueError('Недопустимый тип события')
                        key = emit(db,'manual',visitor,kind,token(payload.get('token')),
                                   token(payload.get('item')),now,parent=payload.get('parent'),fault=payload.get('fault','none'))
                    assigned = db.execute('SELECT variant FROM assignments WHERE run=? AND visitor=?',
                                          ('manual',visitor)).fetchone()
                    response = {'event_id':key,'variant':assigned['variant']}
            self.send(200,response)
        except (ValueError,TypeError,sqlite3.IntegrityError) as error:
            self.send(400,{'error':str(error)})


def token(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',value):
        raise ValueError('Некорректный идентификатор')
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--check',action='store_true',help='Проверить оба сценария в чистой памяти')
    parser.add_argument('--db',type=Path,default=HERE.parent/'data/lab/tracking.sqlite3')
    args = parser.parse_args()
    if args.check:
        with closing(connect(':memory:')) as db, db:
            initialize(db)
            result = replay(db)
            verify(result)
            print(json.dumps({k:{'groups':v['groups'],'events':v['by_kind']} for k,v in result.items()},ensure_ascii=False,indent=2))
        return
    args.db.parent.mkdir(parents=True,exist_ok=True)
    with closing(connect(args.db)) as db:
        initialize(db)
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as server:
        server.db_path = args.db
        print(f'Лаборатория событий: http://127.0.0.1:{server.server_port}/',flush=True)
        server.serve_forever()


if __name__=='__main__':
    main()
