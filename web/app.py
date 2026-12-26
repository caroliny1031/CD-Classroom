import hashlib
import json
import re
from markupsafe import escape
import os
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from datetime import datetime, timedelta

import mistune
from flask import Flask, abort, redirect, render_template, request, make_response
from waitress import serve

app = Flask(__name__)
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import ROOT, connect

ORIGIN = os.environ.get('CLASSROOM_ORIGIN', 'http://127.0.0.1:18746').rstrip('/')
site = urlsplit(ORIGIN)
secure = site.scheme == 'https'
if not site.hostname or (not secure and ORIGIN != 'http://127.0.0.1:18746') or site.path or site.username or site.query or site.fragment:
    raise SystemExit('Use the default local address or an HTTPS origin')
app.config.update(TRUSTED_HOSTS=[site.hostname], MAX_CONTENT_LENGTH=4096)
DB = ROOT/'classroom.db'
AUTH = ROOT/'devices.db'
prefix = '__Host-' if secure else 'local-'
COOKIE = prefix+'study'
FORM_COOKIE = prefix+'study-form'
MONTH = 30 * 86400
TRUSTED = 2  # devices.active: 0 pending, 1 ordinary, 2 sliding renewal
TRUST_WINDOW = 365 * 86400
LABEL = {'document':'教材','lesson':'课堂档案','material':'问题与素材'}
VISIBLE = "(r.kind IN ('material','lesson') OR (r.kind='document' AND r.state='published'))"


def devices():
    db = sqlite3.connect(AUTH)
    db.execute('CREATE TABLE IF NOT EXISTS devices (digest TEXT PRIMARY KEY, label TEXT UNIQUE, active INTEGER, expiry INTEGER)')
    return db


def approve(label):
    with closing(devices()) as db, db:
        changed = db.execute('UPDATE devices SET active=1,expiry=? WHERE label=? AND active=0 AND expiry>?',
                             (time.time()+MONTH,label.upper(),time.time())).rowcount
        if not changed:
            raise SystemExit('No pending device')


@app.after_request
def headers(resp):
    if getattr(request,'renew_device',False) and resp.status_code==200:
        resp.set_cookie(COOKIE,request.cookies[COOKIE],max_age=TRUST_WINDOW,
                        secure=secure,httponly=True,samesite='Lax')
    resp.headers.update({'Cache-Control':'private, no-store','X-Robots-Tag':'noindex, nofollow',
        'Content-Security-Policy':"default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        'X-Content-Type-Options':'nosniff','Referrer-Policy':'same-origin'})
    if resp.mimetype=='text/html' and request.method=='GET' and not request.cookies.get(FORM_COOKIE):
        resp.set_cookie(FORM_COOKIE,request.form_key,secure=secure,httponly=True,samesite='Lax')
    return resp


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@app.before_request
def gate():
    request.form_key=request.cookies.get(FORM_COOKIE) or secrets.token_urlsafe(32)
    if request.endpoint=='static':
        return
    if request.method=='POST':
        origin=request.headers.get('Origin')
        if origin not in (None,'null',ORIGIN):
            abort(403)
        if not secrets.compare_digest(request.form_key.encode(),request.form.get('form_key','').encode()):
            return '页面已过期，请<a href="/">重新打开书房</a>再试。',403
    key=digest(request.cookies.get(COOKIE,''))
    with closing(devices()) as db, db:
        row=db.execute('SELECT active,label FROM devices WHERE digest=? AND expiry>?',(key,time.time())).fetchone()
        if request.endpoint=='logout':
            db.execute('DELETE FROM devices WHERE digest=?',(key,))
            resp=redirect('/')
            resp.delete_cookie(COOKIE,secure=secure)
            return resp
        if row and row[0]:
            if row[0]==TRUSTED and request.endpoint=='study' and request.method=='GET':
                now=time.time()
                request.renew_device=bool(db.execute(
                    'UPDATE devices SET expiry=? WHERE digest=? AND active=? AND expiry>?',
                    (now+TRUST_WINDOW,key,TRUSTED,now)).rowcount)
            return
        if request.endpoint=='pair' and not row:
            db.execute('DELETE FROM devices WHERE expiry<=?',(time.time(),))
            if db.execute('SELECT count(*) FROM devices WHERE active=0').fetchone()[0]>=100:
                abort(429)
            value=secrets.token_urlsafe(32)
            db.execute('INSERT INTO devices VALUES(?,?,0,?)',(digest(value),secrets.token_hex(5).upper(),time.time()+900))
            resp=redirect('/')
            resp.set_cookie(COOKIE,value,max_age=MONTH,httponly=True,secure=secure,samesite='Lax')
            return resp
        return render_template('study.html',locked=True,label=row[1] if row else None)


@app.post('/pair')
@app.post('/logout',endpoint='logout')
def pair():
    return redirect('/')


@app.template_filter('datecn')
def datecn(text):
    return (datetime.fromisoformat(text)+timedelta(hours=8)).strftime('%Y.%m.%d')


class Reader(mistune.HTMLRenderer):
    def image(self,text,url,title=None):
        return text

    def heading(self,text,level,**attrs):
        hit=re.match(r'^(?:第\s*)?(\d{1,4})(?:\s|讲|[.、])',text)
        if self.chapter and hit and level in (2,3):
            n=int(hit[1])
            attrs['id']=f'lecture-{n}'
            links=''.join(f'<a href="/read/{d["id"]}?course={self.course}">{escape(d["short"])}</a>'
                          for d in self.extras if n in d['numbers'])
            return super().heading(text,level,**attrs)+(f'<div class="pairing">配套阅读 {links}</div>' if links else '')
        return super().heading(text,level,**attrs)


def shelves(sql,course):
    docs=[]
    for row in sql('''SELECT l.id,l.root,l.title,k.book,k.section,k.lectures,k.position FROM library l
        JOIN shelf s ON s.record=l.id LEFT JOIN catalog k ON k.root=l.root AND k.course=s.course
        WHERE s.course=? AND l.kind='document' AND l.id IN (SELECT max(id) FROM library GROUP BY root)
        ORDER BY CASE k.section WHEN 'text' THEN 1 WHEN 'case' THEN 2 WHEN 'practice' THEN 3 ELSE 4 END,
                 k.book,k.position,l.id''',(course,)):
        docs.append(dict(row,short=re.sub(r'^配套讲义[^｜]*｜','',row['title']),numbers=json.loads(row['lectures'] or '[]')))
    return docs


@app.get('/')
@app.get('/read/<int:rid>')
def study(rid=None):
    if rid is not None and rid>=2**63:
        abort(404)
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        sql=db.execute
        sql('BEGIN')
        sql('''CREATE TEMP VIEW library AS WITH RECURSIVE chain(id,root) AS (
            SELECT id,id FROM records WHERE previous IS NULL UNION ALL
            SELECT r.id,c.root FROM records r JOIN chain c ON r.previous=c.id)
            SELECT r.id,r.title,r.kind,r.body,r.created,c.root FROM records r
            JOIN chain c ON c.id=r.id WHERE '''+VISIBLE)
        courses=sql('SELECT * FROM courses ORDER BY subject,name').fetchall()
        course=request.args.get('course',0,type=int)
        if course and not any(c['id']==course for c in courses):
            abort(404)
        if rid is not None:
            item=sql('SELECT * FROM library WHERE id=?',(rid,)).fetchone()
            if not item:
                abort(404)
            links=sql('''SELECT DISTINCT l.id,l.kind,l.title FROM library l JOIN sources s
                ON (s.source=l.id AND s.record=?) OR (s.record=l.id AND s.source=?) ORDER BY l.id DESC''',(rid,rid)).fetchall()
            versions=sql('SELECT id,created FROM library WHERE root=? ORDER BY id DESC',(item['root'],)).fetchall()
            if not course:
                match=sql('SELECT course FROM shelf WHERE record=? ORDER BY course LIMIT 1',(rid,)).fetchone()
                course=match[0] if match else 0
            docs=shelves(sql,course)
            current=next((d for d in docs if d['root']==item['root']),None)
            reader=Reader(escape=True)
            reader.course=course
            reader.chapter=current and current['section']=='text'
            reader.extras=[d for d in docs if d['section'] in ('case','practice')]
            chapters={n:d for d in docs if d['section']=='text' for n in d['numbers']}
            md=mistune.create_markdown(renderer=reader,plugins=['table','strikethrough'])
            response=make_response(render_template('study.html',item=item,labels=LABEL,links=links,versions=versions,
                current=current,chapters=chapters,course=course,html=md(item['body'])))
            if reader.chapter and rid==current['id']:
                response.set_cookie(f'{prefix}chapter-{course}',str(current['root']),max_age=31536000,secure=secure,httponly=True,samesite='Lax')
            return response
        kind=request.args.get('kind','')
        q=request.args.get('q','').strip()[:100]
        page=min(100000,max(1,request.args.get('page',1,type=int)))
        if not q and kind in ('','document') and courses:
            if not course and len(courses)==1:
                course=courses[0]['id']
            selected=next((c for c in courses if c['id']==course),None)
            docs=shelves(sql,course)
            books={}
            for d in docs:
                if d['book']:
                    books.setdefault((d['section'],d['book']),[]).append(d)
            texts=[d for d in docs if d['section']=='text']
            last=request.cookies.get(f'{prefix}chapter-{course}')
            resume=next((d for d in texts if str(d['root'])==last),None)
            start=next((d for d in texts if d['numbers']),texts[0] if texts else None)
            return render_template('study.html',catalog=True,courses=courses,selected=selected,course=course,
                books=books,docs=docs,start=start,resume=resume,labels=LABEL,kind='',q='')
        where=[]
        args=[]
        if course:
            if not any(c['id']==course for c in courses):
                abort(404)
            where.append('r.id IN (SELECT record FROM shelf WHERE course=?)')
            args.append(course)
        if kind in LABEL:
            where.append('r.kind=?')
            args.append(kind)
        if q:
            where.append("instr(lower(r.title||char(10)||r.body),lower(?))")
            args.append(q)
        # A new draft may follow a published chapter; keep the last public version.
        where.append('r.id IN (SELECT max(id) FROM library GROUP BY root)')
        rows=sql('SELECT r.id,title,kind,created,substr(body,1,100) preview FROM library r WHERE '+
                 ' AND '.join(where)+' ORDER BY r.id DESC LIMIT 13 OFFSET ?',(*args,(page-1)*12)).fetchall()
        return render_template('study.html',labels=LABEL,rows=rows[:12],more=len(rows)>12,
            courses=courses,course=course,kind=kind,q=q,page=page)


if __name__=='__main__':
    os.umask(0o077)
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    connect(DB).close()
    if len(sys.argv)==3 and sys.argv[1]=='approve':
        approve(sys.argv[2])
        print("Device approved")
    else:
        serve(app,listen='127.0.0.1:18746',threads=3,url_scheme=site.scheme,max_request_body_size=4096)
