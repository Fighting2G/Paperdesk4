"""Isolated frontend acceptance fixture; never loads GPU models or real API keys."""
import sys, os, json, asyncio, uuid, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
QA_ROOT = ROOT / 'data' / 'frontend-e2e'
QA_ROOT.mkdir(parents=True, exist_ok=True)
SANDBOX = Path(tempfile.mkdtemp(prefix='run-', dir=QA_ROOT))
# api.py creates a module-level app on import, so set its DB path first too.
os.environ['PAPERDESK_DB'] = str(SANDBOX / 'fixture.sqlite3')
sys.path.insert(0, str(ROOT))
from paperdesk import config, local_planner, evidence, research, jobs
from paperdesk.api import create_app
import paperdesk.api as api_module
from paperdesk.models import Paper, SearchPlan, EvidenceAnswer, EvidenceClaim, ResearchOutline
from paperdesk.storage import Store
for key in [*config.FIELDS, 'PAPERDESK_QWEN_MODEL', 'PAPERDESK_QWEN_ADAPTER', 'PAPERDESK_LOCAL_GENERATION']:
    os.environ.pop(key, None)
config.CONFIG_PATH = SANDBOX / 'test-config.json'
config.CONFIG_PATH.write_text(json.dumps({'GENERATION_MODE': 'api', 'LLM_BASE_URL':'https://example.invalid/v1','LLM_API_KEY':'test-only', 'LLM_MODEL':'qa-model'}),encoding='utf-8')
local_planner.configured = lambda: False
local_planner.available = lambda: True
store = Store(SANDBOX / 'fixture.sqlite3')
store.add_collection('交通流量预测')
collection = store.collections()[0]['id']
titles = [
    ('Spatio-Temporal Graph Convolutional Networks: A Deep Learning Framework for Traffic Forecasting', 'B. Yu, H. Yin, Z. Zhu', 2018, 'IJCAI', 5312),
    ('Graph WaveNet for Deep Spatial-Temporal Graph Modeling', 'Z. Wu, S. Pan, G. Long', 2019, 'IJCAI', 3824),
    ('Adaptive Graph Convolutional Recurrent Network for Traffic Forecasting', 'L. Bai, L. Yao, C. Li', 2020, 'NeurIPS', 2106),
    ('Attention Is All You Need', 'A. Vaswani, N. Shazeer, N. Parmar', 2017, 'NeurIPS', 98512),
]
abstract = 'Accurate traffic forecasting is essential for intelligent transportation systems. We propose a spatio-temporal graph neural network to capture complex dependencies in road networks. The model combines graph convolutions with temporal modeling to improve forecasting performance on real-world traffic datasets. Experiments demonstrate effective and efficient prediction over multiple forecasting horizons.'
for i,(title, authors, year, venue, citations) in enumerate(titles):
    paper = store.put_paper(Paper(id=f'qa-paper-{i}', title=title, authors=authors.split(', '), year=year, venue=venue, abstract=abstract, sources=['arxiv','openalex'], citation_count=citations, open_access=True, doi=f'10.0000/qa-{i}',url='https://arxiv.org/abs/1709.04875'))
    if i < 3:
        store.favorite(paper['id'])
    store.update_meta(paper['id'], {'notes':'关注时空依赖的建模方式，并对照 MAE / RMSE 指标。' if i==0 else '', 'tags':['交通预测','图神经网络'] if i==0 else ['时空建模'], 'reading_status':'reading' if i==0 else 'unread', 'collection_id':collection if i<3 else ''})
    if i==0:
        path=SANDBOX/'paper.txt'
        content='To evaluate traffic forecasting, we report three metrics: MAE, RMSE and MAPE. Lower values indicate better performance. The proposed model uses graph convolution and temporal convolution to learn spatial and temporal dependencies.'
        path.write_text(content,encoding='utf-8')
        store.save_document(paper['id'], {'filename':'paper.txt','path':str(path),'pages':2,'parsed_pages':2,'chunk_count':2,'characters':len(content),'status':'ready'},[{'id':'qa-e1','page':1,'text':content},{'id':'qa-e2','page':2,'text':'The model is evaluated on METR-LA and PEMS-BAY traffic datasets using a temporal train validation and test split.'}])

def search_result(request):
    return {'id':uuid.uuid4().hex,'topic':request.topic,'request':request.model_dump(),'plan':{'queries':['traffic forecasting graph neural networks'],'focus':'交通流量预测','year_from':None,'year_to':None,'excluded_terms':[]},'mode':'QA 关键词检索','ranking':'bm25','warnings':[], 'sources':[{'source':'arxiv','query':'traffic forecasting','count':4,'error':'','cached':True}], 'papers':[store.paper(f'qa-paper-{i}') for i in range(4)],'raw_count':4,'duration_seconds':0.2,'status':'complete'}
from paperdesk.models import SearchInput
store.save_run(search_result(SearchInput(topic='交通流量预测')))
async def search(request, storage):
    yield {'type':'progress','message':'正在检索隔离测试语料'}
    await asyncio.sleep(3.5 if '慢速' in request.topic else 0.5)
    result=search_result(request);storage.save_run(result)
    yield {'type':'plan','plan':result['plan'],'mode':result['mode']}
    yield {'type':'result','result':result}
jobs.search_events=search
async def structured(output_type, system, prompt, **kwargs):
    await asyncio.sleep(.15)
    data=json.loads(prompt) if prompt.startswith('{') else {}
    if 'ok' in output_type.model_fields:
        return output_type(ok=True), {'model': 'qa-model'}
    if output_type is ResearchOutline:
        return ResearchOutline(sections=['研究方法','实验评价','局限与后续方向']), {'model':'qa-model','input_tokens':120,'output_tokens':45}
    if output_type is SearchPlan:
        return SearchPlan(queries=['traffic forecasting evaluation metrics'],focus='查找评价指标'), {'model':'qa-model'}
    items=data.get('evidence',[])
    answer=EvidenceAnswer(claims=[EvidenceClaim(text='该研究使用 MAE、RMSE 和 MAPE 衡量交通流量预测误差，并通过图卷积学习空间依赖。',evidence_ids=[items[0]['id']])] if items else [],limitations='此处仅依据所提供原文片段。')
    return answer, {'model':'qa-model','input_tokens':120,'output_tokens':45}
evidence.structured=structured;research.structured=structured;api_module.structured=structured
from reportlab.pdfgen import canvas
pdf = canvas.Canvas(str(QA_ROOT / 'sample.pdf'))
pdf.drawString(50, 750, 'Evaluation metrics include MAE, RMSE and MAPE for traffic forecasting.')
pdf.save()
scan = canvas.Canvas(str(QA_ROOT / 'scan.pdf'))
scan.setFillColorRGB(.8,.85,.9); scan.rect(80,100,400,550,fill=1,stroke=0)
scan.showPage(); scan.save()
from textwrap import wrap
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
reader_pdf = SANDBOX / 'reader.pdf'
doc = canvas.Canvas(str(reader_pdf), pagesize=(612, 792))
paragraph = ('Accurate traffic forecasting supports intelligent transportation systems. '
             'Spatio-temporal graph networks jointly learn road network dependencies and temporal patterns. '
             'The evaluation compares forecasting errors over multiple horizons using real-world datasets. ')
for number, heading in enumerate(['Introduction', 'Evaluation metrics', 'Results and discussion'], 1):
    doc.setFillColor(HexColor('#53677f')); doc.setFont('Helvetica', 9)
    doc.drawString(44, 757, 'PAPERDESK / DOCUMENT READING STUDY')
    doc.drawRightString(568, 757, f'Page {number} of 3')
    doc.setFillColor(HexColor('#203448')); doc.setFont('Helvetica-Bold', 22)
    doc.drawString(44, 711, heading)
    doc.setFont('STSong-Light', 11); doc.drawString(44, 685, '论文原文阅读 · 保留图表、版式与页码')
    doc.bookmarkPage('page-'+str(number)); doc.addOutlineEntry(heading, 'page-'+str(number), level=0)
    doc.setFillColor(HexColor('#33475b')); doc.setFont('Helvetica', 10)
    for column in range(2):
        y = 645
        text = ('We report MAE, RMSE and MAPE to evaluate traffic forecasting accuracy. ' if number==2 else '') + paragraph * 3
        for line in wrap(text, 48):
            doc.drawString(44 + column*270, y, line); y -= 16
    doc.setFillColor(HexColor('#edf2f8')); doc.rect(44, 100, 524, 140, fill=1, stroke=0)
    doc.setFillColor(HexColor('#446b99'))
    for i, height in enumerate([38, 64, 51, 81, 68, 95]):
        doc.rect(84+i*70, 125, 34, height, fill=1, stroke=0)
    doc.setFont('Helvetica', 9); doc.drawString(44, 75, 'Figure 1. Forecasting performance across six evaluation settings.')
    doc.showPage()
doc.save()
store.put_paper(Paper(id='qa-pdf', title='PDF reader integration study', year=2025, sources=['local'], abstract='We evaluate traffic forecasting using MAE, RMSE and MAPE.'))
store.favorite('qa-pdf')
from paperdesk.documents import parse_document
reader_metadata, reader_chunks = parse_document(reader_pdf, 'qa-pdf', 'reader.pdf')
store.save_document('qa-pdf', reader_metadata, reader_chunks)
app=create_app(store)
if __name__=='__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1',port=8062,log_level='warning')
