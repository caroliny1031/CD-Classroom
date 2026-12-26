"""CD Classroom v0.1: private stdio MCP, immutable records and course checkpoints."""
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(os.environ.get('CLASSROOM_DATA', Path(__file__).resolve().parent/'data')).expanduser().resolve()
os.umask(0o077)


def connect(path):
    db = sqlite3.connect(path, timeout=8)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS courses(
      id INTEGER PRIMARY KEY, subject TEXT, name TEXT, UNIQUE(subject,name));
    CREATE TABLE IF NOT EXISTS records(
      id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
      context TEXT NOT NULL, state TEXT NOT NULL, previous INTEGER UNIQUE REFERENCES records,
      created TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
    CREATE TABLE IF NOT EXISTS shelf(
      course INTEGER REFERENCES courses, record INTEGER REFERENCES records, PRIMARY KEY(course,record));
    CREATE TABLE IF NOT EXISTS sources(
      record INTEGER REFERENCES records, source INTEGER REFERENCES records, PRIMARY KEY(record,source));
    CREATE TABLE IF NOT EXISTS catalog(
      course INTEGER REFERENCES courses, root INTEGER REFERENCES records,
      section TEXT NOT NULL, book TEXT NOT NULL, position INTEGER NOT NULL,
      lectures TEXT NOT NULL, PRIMARY KEY(course,root));
    ''')
    return db


TOOLS = {}
I = {'type':'integer','minimum':1}
T = {'type':'string','minLength':1,'maxLength':120000}
IDS = {'type':'array','items':I,'uniqueItems':True,'maxItems':60}


def tool(name, desc, required='', /, **props):
    TOOLS[name] = dict(name=name, description='CD Classroom 私人教学，仅限已授权的教学用途。'+desc,
        inputSchema=dict(type='object',properties=props,required=required.split(),additionalProperties=False))


tool('course_catalog','查看课程最新文档、在架分类、讲次和待编目文档。','course',course=I)
tool('shelve_document','编目或移动课程中的文档，传任一版本编号。section：schedule 课表、plan 规划、text 主教材、case 案例、practice 实操、book 其他书；书籍需 book 书名，同名同类成册。position 正整数排序，lectures 为关联讲次数字列表，省略即清空。新版沿用目录。','course record section position',course=I,record=I,section={'type':'string','enum':['schedule','plan','text','case','practice','book']},position=I,book=T,lectures=IDS)
tool('create_course','按学科和课名建课，重复返回原编号。','subject name',subject=T,name=T)
tool('list_courses','上课前列课程和最近进度；多门不明确时先确认。')
tool('resume_teaching','开始或续课时按课程取最新完整备课摘要、近期课堂、素材及教材索引。','course',course=I)
tool('save_teaching_notes','保存完整备课快照（进度、疑问、掌握依据、有效讲法、待办、下次开场）；旧版保留。','course notes',course=I,notes=T)
tool('save_lesson','下课或中断时一次保存课堂档案和完整备课快照 notes（含下次开场）。只存教学内容，区分摘要和原话。','course title body notes',course=I,title=T,body=T,notes=T,sources=IDS)
tool('capture_material','随时收素材，无需开课。body 保留原话，无原文时注明转述；context 另记来源时间背景、解答。可不分类。','title body',title=T,body=T,context=T,courses=IDS)
tool('link_material','把收集箱素材追加到一门或多门课，原话不变。','record courses',record=I,courses=IDS)
tool('save_document','逐章新建或修订，title 用书名及章名，body 完整 Markdown。修订请传最新版本 previous；恢复时将旧正文存成新版。默认 draft，发布写 published。sources 填原始问题或课堂记录编号；自动继承出处，省略 courses 继承原课程。','title body',title=T,body=T,previous=I,courses=IDS,sources=IDS,context=T,state={'type':'string','enum':['draft','published']})
tool('read_document','按记录编号读取任意一版教材、原始素材、课堂或备课本，含出处、引用和相邻版本。长文按字符 offset 翻页。','record',record=I,offset={'type':'integer','minimum':0})
tool('search_library','按关键词、课程、类型、发布状态查历史记录，空条件列最近记录。仅限教师。',query=T,course=I,kind={'type':'string','enum':['lesson','notes','material','document']},state={'type':'string','enum':['draft','published']},offset={'type':'integer','minimum':0})


def valid(v, spec):
    if 'enum' in spec:
        return v in spec['enum']
    if spec == T:
        return isinstance(v,str) and v.strip() and len(v)<=120000
    if spec == IDS:
        return isinstance(v,list) and len(v)<=60 and all(valid(x,I) for x in v) and len(set(v))==len(v)
    return type(v) is int and spec['minimum']<=v<2**63


def run(db, name, a):
    spec = TOOLS[name]['inputSchema']
    if not set(spec['required'])<=a.keys() or any(not valid(v,spec['properties'][k]) for k,v in a.items()):
        raise ValueError('参数缺失或格式错误')
    if any(len(a.get(k,''))>160 for k in ('subject','name','title')) or len(a.get('notes',''))>4000:
        raise ValueError('标题最多160字，备课快照最多4000字')
    sql = db.execute
    def one(q,*args):
        r = sql(q,args).fetchone()
        if not r:
            raise ValueError('编号不存在或类型不匹配')
        return dict(r)
    def ids(q,x):
        return [r[0] for r in sql(q,(x,))]
    def index(where,args,limit=20):
        return [dict(r) for r in sql('''SELECT id,kind,title,state,previous,created,substr(body,1,120) preview
            FROM records WHERE '''+where+' ORDER BY id DESC LIMIT ? OFFSET ?',(*args,limit,a.get('offset',0)))]

    with db:
        sql('BEGIN' if name in ('list_courses','search_library','read_document','resume_teaching') else 'BEGIN IMMEDIATE')
        if name=='create_course':
            key = (a['subject'].strip(),a['name'].strip())
            sql('INSERT OR IGNORE INTO courses(subject,name) VALUES(?,?)',key)
            return one('SELECT * FROM courses WHERE subject=? AND name=?',*key)
        if name=='list_courses':
            return [dict(r) for r in sql('''SELECT c.*,r.created,substr(r.body,1,120) progress FROM courses c
                LEFT JOIN records r ON r.id=(SELECT max(record) FROM shelf JOIN records ON id=record
                WHERE course=c.id AND kind='notes') ORDER BY r.id DESC''')]
        c = a.get('course')
        scoped = 'id IN (SELECT record FROM shelf WHERE course=?)'
        if c:
            course = one('SELECT * FROM courses WHERE id=?',c)
        if name in ('course_catalog','shelve_document'):
            rows=sql('''WITH RECURSIVE chain(id,root) AS (
              SELECT id,id FROM records WHERE kind='document' AND previous IS NULL
              UNION ALL SELECT r.id,c.root FROM records r JOIN chain c ON r.previous=c.id)
              SELECT r.id,r.title,r.state,c.root,k.section,k.book,k.position,k.lectures
              FROM chain c JOIN records r ON r.id=c.id JOIN shelf s ON s.record=r.id
              LEFT JOIN catalog k ON k.root=c.root AND k.course=s.course
              WHERE s.course=? ORDER BY k.section,k.book,k.position,r.id''',(c,)).fetchall()
            if name=='course_catalog':
                return [dict(r,lectures=json.loads(r['lectures'] or '[]')) for r in rows]
            entry=next((r for r in rows if r['id']==a['record']),None)
            if not entry:
                raise ValueError('请先把该文档关联到这门课程')
            book='' if a['section'] in ('schedule','plan') else a.get('book','').strip()
            if a['section'] not in ('schedule','plan') and not 1<=len(book)<=100:
                raise ValueError('书名应为1至100字')
            sql('''INSERT INTO catalog VALUES(?,?,?,?,?,?) ON CONFLICT(course,root) DO UPDATE SET
                section=excluded.section,book=excluded.book,position=excluded.position,lectures=excluded.lectures''',
                (c,entry['root'],a['section'],book,a['position'],json.dumps(sorted(a.get('lectures',[])))))
            return dict(course=c,root=entry['root'],book=book,section=a['section'])
        if name=='resume_teaching':
            notes = sql("SELECT id,body,created FROM records WHERE kind='notes' AND "+scoped+' ORDER BY id DESC LIMIT 1',(c,)).fetchone()
            return dict(course=course,notes=dict(notes) if notes else None,
                lessons=index(scoped+" AND kind='lesson'",[c],3),materials=index(scoped+" AND kind='material'",[c],5),
                chapters=index(scoped+" AND kind='document' AND NOT EXISTS(SELECT 1 FROM records v WHERE v.previous=records.id)",[c],8))
        if name=='search_library':
            where,args = (scoped,[c]) if c else ('1',[])
            for key in ('kind','state'):
                if key in a:
                    where+=' AND '+key+'=?'
                    args.append(a[key])
            return index(where+" AND instr(lower(title||char(10)||body||char(10)||context),lower(?))",args+[a.get('query','')])
        rid = a.get('record')
        shelves = 'SELECT course FROM shelf WHERE record=?'
        refs = 'SELECT source FROM sources WHERE record=?'
        if name=='read_document':
            r = one('SELECT * FROM records WHERE id=?',rid)
            start = a.get('offset',0)
            end = start+6000
            r['next_offset'] = end if max(len(r[k]) for k in ('body','context'))>end else None
            for k in ('body','context'):
                r[k]=r[k][start:end]
            return dict(r,courses=ids(shelves,rid),sources=ids(refs,rid),cited_by=ids('SELECT record FROM sources WHERE source=?',rid),newer=ids('SELECT id FROM records WHERE previous=?',rid))
        courses = a.get('courses',[c] if c else [])
        if name=='link_material':
            one("SELECT id FROM records WHERE id=? AND kind='material'",rid)
            for x in courses:
                sql('INSERT OR IGNORE INTO shelf VALUES(?,?)',(x,rid))
            return dict(record=rid,courses=ids(shelves,rid))
        prev = a.get('previous')
        sources = set(a.get('sources',[]))
        if prev:
            one("SELECT id FROM records WHERE id=? AND kind='document'",prev)
            if ids('SELECT id FROM records WHERE previous=?',prev):
                raise ValueError('已有新版，请先读取最新修订')
            courses = a.get('courses',ids(shelves,prev))
            sources.update(ids(refs,prev))
        def add(kind,title,body,links,version=None,state='',context=''):
            n = sql('INSERT INTO records(kind,title,body,context,state,previous) VALUES(?,?,?,?,?,?)',
                    (kind,title,body,context,state,version)).lastrowid
            for x in courses:
                sql('INSERT INTO shelf VALUES(?,?)',(x,n))
            for x in links:
                one("SELECT id FROM records WHERE id=? AND id<? AND kind!='notes'",x,n)
                sql('INSERT INTO sources VALUES(?,?)',(n,x))
            return n
        result = {}
        if name!='save_teaching_notes':
            kind = {'save_document':'document','save_lesson':'lesson','capture_material':'material'}[name]
            result['record']=add(kind,a['title'],a['body'],sources,prev,a.get('state','draft' if kind=='document' else ''),a.get('context',''))
        if 'notes' in a:
            result['notes']=add('notes','备课快照',a['notes'],list(result.values()))
        return result


def snapshot(db, folder):
    folder.mkdir(mode=0o700,exist_ok=False)
    copy = sqlite3.connect(folder/'classroom.db')
    db.backup(copy)
    if copy.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or copy.execute('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('invalid copy')
    copy.row_factory=sqlite3.Row
    with (folder/'export.json').open('x') as out:
        json.dump({t:[dict(r) for r in copy.execute('SELECT * FROM '+t)] for t in ('courses','records','shelf','sources','catalog')},out,ensure_ascii=False)
    copy.close()


def serve(db):
    for line in sys.stdin:
        reply={'jsonrpc':'2.0','id':None}
        try:
            req=json.loads(line)
            if 'id' not in req:
                continue
            reply['id']=req['id']
            method=req['method']
            p=req.get('params',{})
            if method=='initialize':
                version=p.get('protocolVersion')
                reply['result']=dict(protocolVersion=version if version in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25') else '2025-06-18',capabilities={'tools':{}},serverInfo={'name':'cd_classroom','version':'0.1.0'})
            elif method=='tools/list':
                reply['result']={'tools':list(TOOLS.values())}
            elif method=='tools/call':
                try:
                    text=json.dumps(run(db,p['name'],p.get('arguments',{})),ensure_ascii=False)
                    error=False
                except Exception as exc:
                    text=str(exc) if type(exc)==ValueError else '操作失败，请检查参数、引用编号或数据库状态'
                    error=True
                reply['result']=dict(content=[dict(type='text',text=text)],isError=error)
            elif method=='ping':
                reply['result']={}
            else:
                reply['error']=dict(code=-32601,message='Unknown method')
        except Exception:
            reply['error']=dict(code=-32600,message='Invalid request')
        print(json.dumps(reply,ensure_ascii=False),flush=True)


if __name__=='__main__':
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    db=connect(ROOT/'classroom.db')
    if sys.argv[1:]==['backup']:
        import shutil
        backups=ROOT/'backups'
        backups.mkdir(exist_ok=True)
        now=dt.datetime.now(dt.timezone.utc)
        snapshot(db,backups/now.strftime('%Y%m%dT%H%M%S%fZ'))
        for old in backups.glob('????????T????????????Z'):
            if old.stat().st_mtime<now.timestamp()-30*86400:
                shutil.rmtree(old)
    else:
        serve(db)
