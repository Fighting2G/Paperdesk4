from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from paperdesk import config, local_planner
from paperdesk.api import create_app
from paperdesk.storage import Store
from test_workbench import wait_job


def test_image_only_pdf_can_be_read_without_invented_text(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'CONFIG_PATH', tmp_path / 'config.json')
    monkeypatch.setattr(local_planner, 'configured', lambda: False)
    for field in [*config.FIELDS, 'PAPERDESK_LOCAL_GENERATION']:
        monkeypatch.delenv(field, raising=False)
    path = tmp_path / 'scan.pdf'
    pdf = canvas.Canvas(str(path))
    pdf.rect(30, 50, 400, 600, fill=1)
    pdf.showPage()
    pdf.save()
    store = Store(tmp_path / 'workbench.sqlite3')
    with TestClient(create_app(store)) as client:
        response = client.post('/api/import/pdf', files={'file': ('scan.pdf', path.read_bytes(), 'application/pdf')})
        assert response.status_code == 202
        job = wait_job(client, response.json()['id'])
        assert job['status'] == 'completed', job
        document = job['result']['document']
        assert document['status'] == 'image_only' and document['pages'] == 1
        assert document['chunk_count'] == 0 and 'OCR' in document['warning']
        paper_id = job['payload']['paper_id']
        original = client.get('/api/papers/' + paper_id + '/file')
        assert original.status_code == 200 and original.content == path.read_bytes()
        assert client.get('/api/papers/' + paper_id + '/chunks').json() == []
        question = client.post('/api/jobs/question', json={'question': 'What are the metrics?', 'paper_ids': [paper_id]}).json()
        answer = wait_job(client, question['id'])['result']
        assert answer['evidence'] == [] and answer['claims'] == []
