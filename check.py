import tempfile, json
from pathlib import Path
from server import connect, snapshot, run

with tempfile.TemporaryDirectory() as t:
    root=Path(t)
    db=connect(root/'a.db')
    def call(name,/,**args):
        return run(db,name,args)
    a,b=[call('create_course',subject='计算机',name=x)['id'] for x in ('基础','架构')]
    q=call('capture_material',title='问',body=' 为什么？ ' )['record']
    call('link_material',record=q,courses=[a,b])
    for c in (a,b,a):
        call('save_lesson',course=c,title='课',body='课堂记录',notes=str(c),sources=[q])
    call('save_teaching_notes',course=b,notes='暂停')
    v1=call('save_document',title='第一章',body='原稿',courses=[a],sources=[q])['record']
    v2=call('save_document',title='第一章',body='新版',previous=v1,state='published')['record']
    try:
        call('save_document',title='旧',body='冲突',previous=v1)
        raise AssertionError
    except ValueError: pass
    try:
        call('save_lesson',course=a,title='错误',body='错误',notes='错误',sources=[9999])
        raise AssertionError
    except ValueError: pass
    assert not call('search_library',query='错误')
    snapshot(db,root/'copy')
    db.close()
    db=connect(root/'copy/classroom.db')
    assert len(json.loads((root/'copy/export.json').read_text())['courses'])==2
    assert len(call('list_courses'))==2
    assert call('resume_teaching',course=a)['notes']['body']==str(a)
    other=call('resume_teaching',course=b)
    assert other['notes']['body']=='暂停' and not other['chapters'] and len(other['lessons'])==1
    assert call('read_document',record=v1)['newer']==[v2]
    assert call('read_document',record=v2)['sources']==[q]
    assert call('read_document',record=q)['body']==' 为什么？ '
    assert call('search_library',course=a,query='新版')[0]['id']==v2
    print('PASS: course isolation, snapshot recovery, rollback, revision conflict, references, search, export')
