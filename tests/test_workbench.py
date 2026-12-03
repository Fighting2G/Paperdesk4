import asyncio
import copy
import json
import time

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from paperdesk import config, evidence, research
from paperdesk.api import create_app
from paperdesk.documents import parse_document, check_download_url
from paperdesk.llm import ModelUnavailable
from paperdesk.models import Paper, EvidenceAnswer, QuestionInput, ResearchOutline
from paperdesk.storage import Store


@pytest.fixture(autouse=True)
def isolated_config(monkeypatch, tmp_path):
    monkeypatch.setattr(config, 'CONFIG_PATH', tmp_path / 'config.json')
    for key in config.FIELDS:
        monkeypatch.delenv(key, raising=False)


def seed(store):
    return store.put_paper(Paper(id='paper1', title='Retrieval evaluation study',
                                abstract='The method evaluates retrieval quality and faithfulness using annotated evidence.'))


def wait_job(client, key):
    for _ in range(100):
        value = client.get('/api/jobs/'+key).json()['job']
        if value['status'] not in {'queued', 'running'}:
            return value
        time.sleep(.03)
    pytest.fail('job did not finish')


def test_settings_never_return_secrets(tmp_path):
    c = TestClient(create_app(Store(tmp_path/'db')))
    values = {'LLM_API_KEY':'private-test-key','LLM_BASE_URL':'https://example.invalid/v1','LLM_MODEL':'test'}
    r = c.put('/api/settings', json=values)
    assert r.status_code == 200 and r.json()['model_configured']
    assert 'private-test-key' not in r.text
    assert 'private-test-key' not in c.get('/api/settings').text
    c.put('/api/settings', json={'LLM_API_KEY':''})
    assert config.value('LLM_API_KEY') == 'private-test-key'
    assert c.put('/api/settings', json={'LLM_BASE_URL':'https://x/?key=secret'}).status_code == 422


def test_pdf_pages_and_blank_pdf(tmp_path):
    path = tmp_path/'source.pdf'
    pdf = canvas.Canvas(str(path))
    pdf.drawString(60, 750, 'Page one: retrieval methods compare evidence and evaluate context relevance.')
    pdf.showPage()
    pdf.drawString(60, 750, 'Page two: faithfulness results report limitations and experimental conditions.')
    pdf.save()
    meta, chunks = parse_document(path,'p','source.pdf')
    assert meta['pages'] == 2 and {c['page'] for c in chunks} == {1,2}
    assert all(c['id'] for c in chunks)
    blank = canvas.Canvas(str(tmp_path/'blank.pdf'))
    blank.showPage()
    blank.save()
    with pytest.raises(ValueError, match='OCR'):
        parse_document(tmp_path/'blank.pdf','p','blank.pdf')


def test_import_question_report_and_exports(tmp_path):
    store = Store(tmp_path/'db')
    with TestClient(create_app(store)) as client:
        response = client.post('/api/import/text',json={'title':'Evaluation notes','text':'Retrieval evaluation uses context relevance. Faithfulness measures agreement with the provided evidence. No benchmark scores are supplied.'})
        assert response.status_code == 202 and 'path' not in response.json()['payload']
        job = wait_job(client,response.json()['id'])
        assert job['status'] == 'completed', job
        key = job['payload']['paper_id']
        p = client.get('/api/papers/'+key).json()
        assert p['saved'] and p['document']['chunk_count'] >= 1
        assert 'path' not in p['document']
        assert client.get('/api/papers/'+key+'/file').status_code == 200
        q = client.post('/api/jobs/question',json={'question':'How is faithfulness measured?','paper_ids':[key]}).json()
        answer = wait_job(client,q['id'])['result']
        assert answer['mode'] == 'evidence_only' and answer['evidence'] and not answer['claims']
        r = client.post('/api/jobs/report',json={'topic':'retrieval evaluation','paper_ids':[key]}).json()
        report = wait_job(client,r['id'])
        assert report['status'] == 'completed' and report['result']['mode'] == 'evidence_only'
        assert '原文证据汇编' in client.get('/api/jobs/'+r['id']+'/export').text
        assert client.get('/api/export?format=ris&ids='+key).text.startswith('TY  - GEN')
        assert len(client.get('/api/export?format=json').json()) == 1
        chunks = client.get('/api/papers/'+key+'/chunks').json()
        assert 'vector' not in chunks[0]
    assert Store(tmp_path/'db').paper(key)['document']


def test_library_meta_and_origin_guard(tmp_path):
    store = Store(tmp_path/'db'); seed(store)
    client = TestClient(create_app(store))
    collection = client.post('/api/collections',json={'name':'RAG'}).json()[0]
    meta = {'notes':'Keep this note','tags':['evaluation'],'reading_status':'reading','collection_id':collection['id']}
    assert client.patch('/api/papers/paper1/meta',json=meta).json()['meta'] == meta
    assert Store(tmp_path/'db').paper('paper1')['meta'] == meta
    assert client.post('/api/favorites/paper1',headers={'origin':'https://unrelated.example'}).status_code == 403
    assert client.post('/api/import/pdf',files={'file':('bad.pdf',b'fake','application/pdf')}).status_code == 422
    assert client.get('/api/jobs/missing').status_code == 404
    assert client.get('/static/app.js').headers['content-type'].startswith('text/javascript')


def test_job_recovery_retains_checkpoint(tmp_path):
    store = Store(tmp_path/'db')
    job = store.create_job('report',{'topic':'test','paper_ids':[]})
    store.update_job(job['id'],status='running',checkpoint={'notes':{'paper':'saved'}})
    reopened = Store(tmp_path/'db'); reopened.recover_jobs()
    assert reopened.job(job['id'])['status'] == 'interrupted'
    assert reopened.job(job['id'])['checkpoint']['notes']['paper'] == 'saved'


def test_invalid_citations_are_removed():
    output = EvidenceAnswer(claims=[{'text':'Supported','evidence_ids':['known']},
        {'text':'Invented citation','evidence_ids':['unknown']},{'text':'Uncited','evidence_ids':[]}])
    valid, rejected = evidence.validate_claims(output,[{'id':'known'}])
    assert rejected == 2 and valid == [{'text':'Supported','evidence_ids':['known']}]


def test_question_generated_claims_are_grounded(monkeypatch,tmp_path):
    store=Store(tmp_path/'db'); seed(store)
    monkeypatch.setattr(config,'configured',lambda:True)
    async def model(*args,**kwargs):
        return EvidenceAnswer(claims=[{'text':'Uses faithfulness','evidence_ids':['abstract-paper1']},
             {'text':'Fabricated result','evidence_ids':['does-not-exist']}]),{'input_tokens':20,'output_tokens':10}
    monkeypatch.setattr(evidence,'structured',model)
    result=asyncio.run(evidence.answer_question(store,QuestionInput(question='faithfulness',paper_ids=['paper1'])))
    assert result['mode']=='generated' and len(result['claims'])==1 and result['warnings']


def test_report_resume_does_not_repeat_completed_stages(monkeypatch,tmp_path):
    store=Store(tmp_path/'db');seed(store)
    monkeypatch.setattr(config,'configured',lambda:True)
    checkpoint={}; calls=[]; fail=True
    async def model(output_type,system,prompt,**kwargs):
        nonlocal fail
        info=json.loads(prompt);calls.append(info)
        if output_type is ResearchOutline:
            return ResearchOutline(sections=['Methods','Limitations']),{}
        if info.get('section')=='Limitations' and fail:
            raise ModelUnavailable('temporary quota error')
        return EvidenceAnswer(claims=[{'text':'Supported statement','evidence_ids':['abstract-paper1']}]),{}
    def save(value): checkpoint.clear();checkpoint.update(copy.deepcopy(value))
    monkeypatch.setattr(research,'structured',model)
    payload={'topic':'retrieval','paper_ids':['paper1']}
    with pytest.raises(ModelUnavailable):
        asyncio.run(research.make_report(store,payload,checkpoint,save,lambda e:None))
    assert len(checkpoint['sections'])==1 and 'analysis' in checkpoint
    before=len(calls);fail=False
    result=asyncio.run(research.make_report(store,payload,checkpoint,save,lambda e:None))
    assert len(calls)==before+1 and len(result['sections'])==2
    assert '[E1]' in result['markdown']


def test_vector_fallback_and_profile_change(monkeypatch,tmp_path):
    store=Store(tmp_path/'db');seed(store)
    store.save_document('paper1',{'filename':'text.txt'},[{'id':'a','page':1,'text':'retrieval relevance evidence'}])
    store.save_vectors([('a',[1.0,0.0])],'current')
    monkeypatch.setattr(evidence,'embedding_profile',lambda:'current')
    async def bad(*args): raise RuntimeError('secret remote error')
    monkeypatch.setattr(evidence,'embed',bad)
    result,mode,warnings=asyncio.run(evidence.retrieve(store,['paper1'],'retrieval'))
    assert result and mode=='BM25' and warnings and 'secret' not in str(warnings)
    monkeypatch.setattr(evidence,'embedding_profile',lambda:'different')
    _,mode,warnings=asyncio.run(evidence.retrieve(store,['paper1'],'retrieval'))
    assert mode=='BM25' and not warnings


def test_bm25_chinese_and_irrelevant_query():
    scores=evidence.bm25('长期记忆',['这篇论文研究长期记忆机制。','This is a chemistry paper.'])
    assert scores[0]>0 and scores[1]==0


def test_local_question_rerun_uses_fulltext_and_report_exports_citations(monkeypatch, tmp_path):
    from paperdesk import llm, local_planner

    store = Store(tmp_path/'db')
    seed(store)
    with TestClient(create_app(store)) as client:
        original = client.post('/api/jobs/question', json={
            'question': '这篇论文用的什么指标', 'paper_ids': ['paper1'],
        }).json()
        assert not wait_job(client, original['id'])['result']['evidence']
        store.save_document('paper1', {'filename': 'source.pdf'}, [
            {'id': 'appendix', 'page': 11, 'text': 'As for metrics, we use two probabilistic metrics: CRPS and MIS.'},
            {'id': 'metrics', 'page': 7, 'text': 'To evaluate point prediction accuracy and uncertainty, we report MAE, RMSE and MAPE, along with two probabilistic metrics: CRPS and MIS.'},
        ])
        monkeypatch.setattr(local_planner, 'available', lambda: False)
        assert client.put('/api/settings', json={'GENERATION_MODE': 'local'}).status_code == 422
        assert client.put('/api/settings', json={'GENERATION_MODE': 'other'}).status_code == 422
        monkeypatch.setattr(local_planner, 'available', lambda: True)
        assert client.put('/api/settings', json={'GENERATION_MODE': 'local'}).json()['local_generation']

        def local_model(output_type, system, prompt):
            assert output_type is EvidenceAnswer
            first = json.loads(prompt)['evidence'][0]
            assert first['id'] == 'metrics' and first['page'] == 7
            return EvidenceAnswer(claims=[{'text': 'MAE、RMSE、MAPE、CRPS 和 MIS',
                                           'evidence_ids': [first['id']]}]), {'model': 'local'}

        monkeypatch.setattr(local_planner, 'generate_structured', local_model)
        rerun = client.post(f"/api/jobs/{original['id']}/rerun")
        assert rerun.status_code == 202 and rerun.json()['id'] != original['id']
        result = wait_job(client, rerun.json()['id'])['result']
        assert result['usage']['model'] == 'local' and result['claims'][0]['evidence_ids'] == ['metrics']
        assert not wait_job(client, original['id'])['result']['claims']
        report = client.post('/api/jobs/report', json={'topic': '评价指标', 'paper_ids': ['paper1']}).json()
        assert wait_job(client, report['id'])['result']['mode'] == 'generated'
        markdown = client.get(f"/api/jobs/{report['id']}/export").text
        assert 'MAE、RMSE、MAPE、CRPS 和 MIS [E1]' in markdown and '第 7 页' in markdown

        import pydantic_ai
        from types import SimpleNamespace

        class FakeAgent:
            def __init__(self, model, output_type, **kwargs):
                self.name = model.model_name
                self.output_type = output_type

            async def run(self, prompt):
                return SimpleNamespace(output=self.output_type(ok=True), usage=SimpleNamespace(
                    input_tokens=1, output_tokens=1, requests=1,
                ))

        monkeypatch.setattr(pydantic_ai, 'Agent', FakeAgent)
        monkeypatch.setenv('PAPERDESK_LOCAL_GENERATION', '1')
        assert llm.local_generation_enabled()
        saved = client.put('/api/settings', json={
            'GENERATION_MODE': 'api', 'LLM_BASE_URL': 'http://127.0.0.1:9000/v1',
            'LLM_API_KEY': 'test-only', 'LLM_MODEL': 'default', 'READ_MODEL': 'read', 'WRITE_MODEL': 'write',
        })
        assert saved.status_code == 200 and not saved.json()['local_generation']
        assert 'test-only' not in saved.text
        assert client.get('/api/settings').json()['GENERATION_MODE'] == 'api'
        tested = client.post('/api/settings/test').json()
        assert tested['ok'] and tested['usage']['model'] == 'read' and tested['write_usage']['model'] == 'write'


def test_local_download_targets_rejected():
    with pytest.raises(ValueError,match='公开网络'):
        asyncio.run(check_download_url('http://127.0.0.1/file.pdf'))
    with pytest.raises(ValueError,match='无效'):
        asyncio.run(check_download_url('file:///private.pdf'))


def test_query_rewrite_only_after_no_match(monkeypatch,tmp_path):
    from paperdesk.models import SearchPlan
    store=Store(tmp_path/'db');seed(store)
    monkeypatch.setattr(config,'configured',lambda:True)
    calls=[]
    async def model(output_type,*args,**kwargs):
        calls.append(output_type)
        if output_type is SearchPlan:
            return SearchPlan(queries=['faithfulness evaluation'],focus='evaluation'),{'input_tokens':10}
        return EvidenceAnswer(claims=[{'text':'评估忠实度','evidence_ids':['abstract-paper1']}]),{}
    monkeypatch.setattr(evidence,'structured',model)
    result=asyncio.run(evidence.answer_question(store,QuestionInput(question='这篇论文使用什么评估方法',paper_ids=['paper1'])))
    assert result['evidence'] and result['claims'] and result['query_usage']
    assert calls==[SearchPlan,EvidenceAnswer]


def test_api_mode_retrieves_proposed_model_for_chinese_question(monkeypatch, tmp_path):
    store = Store(tmp_path/'db')
    seed(store)
    store.save_document('paper1', {'filename': 'source.pdf'}, [
        {'id': 'baseline', 'page': 8, 'text': 'We compare the network model with the model architecture of several baselines.'},
        {'id': 'method', 'page': 1, 'text': 'We propose an attention-based graph recurrent network (ExampleNet).'},
    ])
    monkeypatch.setattr(config, 'configured', lambda: True)

    async def model(output_type, system, prompt):
        assert output_type is EvidenceAnswer
        first = json.loads(prompt)['evidence'][0]
        assert first['id'] == 'method'
        return EvidenceAnswer(claims=[{'text': 'ExampleNet', 'evidence_ids': ['method']}]), {'model': 'api'}

    monkeypatch.setattr(evidence, 'structured', model)
    result = asyncio.run(evidence.answer_question(store, QuestionInput(
        question='文章使用的模型是什么', paper_ids=['paper1'],
    )))
    assert result['mode'] == 'generated' and result['claims'][0]['evidence_ids'] == ['method']


def test_cancel_and_resume_background_task(monkeypatch,tmp_path):
    import paperdesk.jobs as jobs
    store=Store(tmp_path/'db');seed(store)
    async def slow(*args):
        await asyncio.sleep(30)
    monkeypatch.setattr(jobs,'answer_question',slow)
    with TestClient(create_app(store)) as client:
        job=client.post('/api/jobs/question',json={'question':'test question','paper_ids':['paper1']}).json()
        result=client.post('/api/jobs/'+job['id']+'/cancel')
        assert result.json()['status']=='cancelled'
        assert client.post('/api/jobs/'+job['id']+'/resume').status_code==200
        assert client.post('/api/jobs/'+job['id']+'/resume').status_code==409
        assert client.post('/api/jobs/'+job['id']+'/cancel').json()['status']=='cancelled'


def test_reindex_keeps_document_and_chunks(tmp_path):
    store=Store(tmp_path/'db');seed(store)
    store.save_document('paper1',{'filename':'original.txt','chunk_count':1},[{'id':'chunk1','page':None,'text':'original retrieval evidence'}])
    with TestClient(create_app(store)) as client:
        job=client.post('/api/papers/paper1/reindex').json()
        result=wait_job(client,job['id'])
        assert result['status']=='completed' and result['checkpoint']['parsed']
        assert store.chunks(['paper1'])[0]['id']=='chunk1'


def test_evaluation_does_not_treat_unjudged_as_irrelevant():
    from scripts.evaluate import score
    result=score([{'id':'a'},{'id':'b'}],{'a':1,'b':None},2)
    assert result['precision_at_k'] is None and result['judgment_coverage']==.5
    assert score([{'id':'a'},{'id':'b'}],{'a':1,'b':0},2)['precision_at_k']==.5


def test_real_structured_wrapper_with_test_model(monkeypatch):
    import pydantic_ai.models.openai
    from pydantic_ai.models.test import TestModel
    from paperdesk.llm import structured
    config.save({'LLM_API_KEY':'test-only','LLM_BASE_URL':'https://example.invalid/v1','LLM_MODEL':'test'})
    monkeypatch.setattr(pydantic_ai.models.openai,'OpenAIChatModel',lambda *a,**k:TestModel(
        custom_output_args={'claims':[{'text':'A claim','evidence_ids':['a']}],'limitations':''}))
    answer,usage=asyncio.run(structured(EvidenceAnswer,'Only given evidence','evidence'))
    assert answer.claims[0].evidence_ids==['a'] and usage['requests']==1


def test_missing_citation_count_is_not_zero():
    from paperdesk.retrieval import merge_duplicates
    items=[Paper(id='one',title='Same paper',doi='10.1000/a'),Paper(id='two',title='Same paper',doi='10.1000/a')]
    assert merge_duplicates(items)[0].citation_count is None
    items[1].citation_count=0
    assert merge_duplicates(items)[0].citation_count==0
