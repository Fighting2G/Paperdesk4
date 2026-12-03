import asyncio
import io
import json
import shutil
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from paperdesk.api import create_app
from paperdesk.models import Paper
from paperdesk.storage import Store
from paperdesk.library_tools import identifier, parse_bibliography, crossref_paper, csl_json
from paperdesk.backup import create_backup
from scripts.restore_backup import restore


def test_identifier_supported_forms_and_reject_arbitrary_urls():
    assert identifier('https://doi.org/10.1234/ABC')==('doi','10.1234/abc')
    assert identifier('https://arxiv.org/pdf/2309.15217v2.pdf')==('arxiv','2309.15217')
    assert identifier('arXiv:cs/9901001')==('arxiv','cs/9901001')
    for bad in ['https://evil.example/2309.15217','file:///secret','https://arxiv.org.evil.test/abs/2309.15217']:
        with pytest.raises(ValueError): identifier(bad)


def test_bib_and_ris_parse_with_real_libraries():
    bib='@article{a,title={A {RAG} study},author={Smith, John and Li, Mei},year={2024},doi={10.1234/Test}}'
    papers,warnings=parse_bibliography(bib,'bib')
    assert not warnings and papers[0].title=='A RAG study' and papers[0].year==2024
    assert papers[0].authors==['Smith, John','Li, Mei']
    ris='TY  - JOUR\nTI  - A RAG study\nAU  - Smith, John\nPY  - 2024/02/01\nDO  - 10.1234/Test\nUR  - https://example.org/paper\nER  -\n'
    other,_=parse_bibliography(ris,'ris')
    assert other[0].id==papers[0].id and other[0].url=='https://example.org/paper'


def test_crossref_metadata_and_csl():
    p=crossref_paper({'DOI':'10.1234/TEST','title':['A <i>study</i>'], 'published':{'date-parts':[[2024,2]]},'author':[{'given':'John','family':'Smith'}],'type':'journal-article','abstract':'<jats:p>Text &amp; evidence</jats:p>'})
    assert p.abstract=='Text & evidence' and p.citation_count is None
    assert csl_json([p.model_dump()])[0]['issued']=={'date-parts':[[2024]]}
    assert csl_json([p.model_dump()])[0]['type']=='article-journal'


def test_preview_commit_is_repeatable_and_preserves_user_data(tmp_path):
    store=Store(tmp_path/'db');store.put_paper(Paper(id='existing',title='Existing paper',doi='10.1234/test'))
    store.update_meta('existing',{'notes':'My original notes','tags':['keep'],'reading_status':'reading','collection_id':''})
    client=TestClient(create_app(store))
    bib='@article{a,title={New metadata},year={2024},doi={10.1234/test}}'
    batch=client.post('/api/tools/bibliography/preview',json={'text':bib,'format':'bib'}).json()
    assert store.favorites()==[]
    key=batch['papers'][0]['id']
    endpoint='/api/tools/imports/'+batch['id']+'/commit'
    for _ in range(2):
        result=client.post(endpoint,json={'paper_ids':[key]}).json()
        assert result['imported']==0 and result['duplicates']==1
    assert len(store.favorites())==1
    assert store.paper('existing')['meta']['notes']=='My original notes'
    assert store.paper('existing')['title']=='Existing paper'
    assert store.paper('existing')['year']==2024
    assert client.post(endpoint,json={'paper_ids':['fake']}).status_code==422


def test_bulk_validation_rolls_back_every_change(tmp_path):
    store=Store(tmp_path/'db');store.put_paper(Paper(id='one',title='One'))
    client=TestClient(create_app(store))
    assert client.post('/api/tools/bulk',json={'paper_ids':['one','missing'],'saved':True}).status_code==422
    assert not store.paper('one')['saved']
    collection=store.add_collection('First')[0]
    response=client.post('/api/tools/bulk',json={'paper_ids':['one'],'saved':True,'reading_status':'read','collection_id':collection['id']})
    assert response.status_code==200 and store.paper('one')['meta']['reading_status']=='read'
    assert client.patch('/api/tools/collections/'+collection['id'],json={'name':'Renamed'}).status_code==200
    assert store.collections()[0]['name']=='Renamed'


def test_backup_roundtrip_and_no_config(tmp_path):
    root=tmp_path/'data';store=Store(root/'db')
    store.put_paper(Paper(id='one',title='Paper'));store.favorite('one')
    documents=root/'documents';documents.mkdir();fulltext=documents/'one.txt';fulltext.write_text('Evidence for the paper',encoding='utf8')
    store.save_document('one',{'path':str(fulltext),'filename':'source.txt'},[{'id':'c','page':None,'text':'Evidence for the paper'}])
    (root/'config.local.json').write_text('secret-test-key')
    archive,folder=create_backup(store)
    try:
        with zipfile.ZipFile(archive) as z:
            assert 'config.local.json' not in z.namelist()
            assert json.loads(z.read('manifest.json'))['credentials_included'] is False
        target=tmp_path/'restored';dbpath=restore(archive,target)
        recovered=Store(dbpath);paper=recovered.paper('one')
        assert paper['saved'] and recovered.chunks(['one'])[0]['text']=='Evidence for the paper'
        from pathlib import Path
        assert Path(paper['document']['path']).read_text()=='Evidence for the paper'
        with pytest.raises(ValueError,match='必须为空'):restore(archive,target)
    finally:shutil.rmtree(folder)


def test_restore_rejects_path_traversal_before_writing(tmp_path):
    archive=tmp_path/'bad.zip'
    with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape','bad')
    with pytest.raises(ValueError,match='不安全路径'):restore(archive,tmp_path/'target')
    assert not (tmp_path/'target').exists()


def test_resolve_route_returns_preview_without_auto_import(monkeypatch,tmp_path):
    import paperdesk.tools_api as module
    async def resolve(value):return Paper(id='resolved',title='Resolved paper')
    monkeypatch.setattr(module,'resolve_identifier',resolve)
    store=Store(tmp_path/'db')
    client=TestClient(create_app(store))
    response=client.post('/api/tools/resolve',json={'value':'2309.15217'})
    assert response.status_code==200 and response.json()['papers'][0]['id']=='resolved'
    assert store.paper('resolved') is None


def test_empty_or_large_bibliography_rejected():
    with pytest.raises(ValueError):parse_bibliography('not bibliography','bib')
    with pytest.raises(ValueError):parse_bibliography('x'*(2*1024*1024+1),'bib')


def test_server_exports_include_notes_and_unknown_counts(tmp_path):
    store=Store(tmp_path/'db')
    for key in ['one','two']:store.put_paper(Paper(id=key,title=key+' | research'))
    store.update_meta('one',{'notes':'Keep this evidence note','reading_status':'read','tags':['RAG'],'collection_id':''})
    client=TestClient(create_app(store))
    assert client.get('/api/tools/reading-list').status_code==422
    reading=client.get('/api/tools/reading-list?ids=one')
    assert reading.status_code==200 and 'Keep this evidence note' in reading.text
    assert 'attachment' in reading.headers['content-disposition']
    comparison=client.get('/api/tools/comparison?ids=one,two')
    assert comparison.status_code==200 and r'one \| research' in comparison.text and '未提供' in comparison.text
    assert client.get('/api/tools/comparison?ids=one').status_code==422


def test_job_list_does_not_reload_entire_report(tmp_path):
    store=Store(tmp_path/'db');job=store.create_job('report',{'topic':'Large report','paper_ids':[]})
    store.update_job(job['id'],status='completed',result={'markdown':'Very long report'},checkpoint={'notes':'large context'})
    client=TestClient(create_app(store))
    summary=client.get('/api/jobs').json()[0]
    assert 'result' not in summary and 'checkpoint' not in summary
    assert client.get('/api/jobs/'+job['id']).json()['job']['result']['markdown']=='Very long report'


def test_new_search_preserves_supplemented_identifiers(tmp_path):
    store=Store(tmp_path/'db')
    store.put_paper(Paper(id='one',title='Paper',doi='10.1234/supplied',citation_count=12,sources=['bibliography']))
    incoming=Paper(id='one',title='Paper',sources=['arxiv']).model_dump()
    store.save_run({'id':'run','topic':'research','papers':[incoming]})
    assert store.paper('one')['doi']=='10.1234/supplied'
    assert store.paper('one')['citation_count']==12
    assert store.paper('one')['sources']==['arxiv','bibliography']
    assert not store.get_run('run')['papers'][0]['doi']  # 保留当次来源原始记录。
