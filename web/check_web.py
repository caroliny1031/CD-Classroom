import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pathlib import Path
import tempfile
import server
import app as w

with tempfile.TemporaryDirectory() as t:
    w.DB=Path(t)/'test.db'
    w.AUTH=Path(t)/'auth.db'
    db=server.connect(w.DB)
    def call(fn,/,**params):
        return server.run(db,fn,params)
    call('create_course',subject='测试',name='课')
    call('save_lesson',title='记录',course=1,body='课堂',notes='private_notes')
    q=call('capture_material',title='原题',body='中文问题<script>',context='teacher_context')['record']
    args=dict(title='第一章',body='**中文** <script>',courses=[1],sources=[q],state='published')
    first=call('save_document',**args)['record']
    second=call('save_document',**args,previous=first)['record']
    draft=call('save_document',title='secret_draft',body='draft',previous=second)['record']
    w.app.testing=True
    c=w.app.test_client()
    base=w.ORIGIN
    def get(path):return c.get(path,base_url=base).get_data(as_text=True)
    assert '第一章' not in get('/read/'+str(first))
    import re
    def post(path,origin='null'):
        key=re.search('name="form_key" value="([^"]+)"',get('/'))[1]
        return c.post(path,base_url=base,headers={'Origin':origin} if origin else {},data={'form_key':key})
    assert post('/pair','https://example.org').status_code==403
    assert c.post('/pair',base_url=base).status_code==403
    assert post('/pair').status_code==302
    w.approve(w.sqlite3.connect(w.AUTH).execute('select label from devices').fetchone()[0])
    home=get('/?course=1&q=中文')
    assert home.count('第一章')==1 and 'secret_draft' not in home
    assert 'private_notes' not in get('/') and '原题' in get('/?q=问题')
    call('shelve_document',course=1,record=first,section='text',book='第一卷',position=1,lectures=[1])
    assert '第一卷' in get('/') and 'secret_draft' not in get('/')
    for i in [2,draft]:assert c.get('/read/'+str(i),base_url=base).status_code==404
    body=get('/read/'+str(second))
    assert '继续学习' in get('/')
    assert '原题' in body and '<strong>中文</strong>' in body and '<script>' not in body and '第 1 版' in body
    assert 'teacher_context' not in get('/read/'+str(q))
    post('/logout',None)
    assert '第一章' not in get('/')
    print('PASS login, logout, teacher isolation, drafts, search, published history, source and escaping')
