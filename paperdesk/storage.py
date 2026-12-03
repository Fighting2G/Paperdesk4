import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .models import Paper
from .models import PaperMeta


class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("PAPERDESK_DB", "data/paperdesk.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS papers (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS favorites (id TEXT PRIMARY KEY REFERENCES papers(id), created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS paper_meta (id TEXT PRIMARY KEY REFERENCES papers(id), payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS collections (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS documents (paper_id TEXT PRIMARY KEY REFERENCES papers(id), payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers(id), page INTEGER, text TEXT NOT NULL, vector TEXT, profile TEXT);
                CREATE INDEX IF NOT EXISTS chunks_paper ON chunks(paper_id);
                CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, checkpoint TEXT NOT NULL DEFAULT '{}', result TEXT, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS job_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS events_job ON job_events(job_id, seq);
                CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, paper_id TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS import_batches (id TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL);
            """)
            db.execute("PRAGMA user_version = 3")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA journal_mode = WAL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def save_run(self, result):
        with self.connect() as db:
            for paper in result["papers"]:
                paper=dict(paper)
                existing=db.execute('SELECT payload FROM papers WHERE id=?',(paper['id'],)).fetchone()
                if existing:
                    old=json.loads(existing[0])
                    for field in ['doi','arxiv_id','abstract','authors','year','url','pdf_url','venue','publication_type']:
                        if not paper.get(field) and old.get(field): paper[field]=old[field]
                    if paper.get('citation_count') is None and old.get('citation_count') is not None:paper['citation_count']=old['citation_count']
                    for field in ['sources','source_ids']:paper[field]=list(dict.fromkeys(paper.get(field,[])+old.get(field,[])))
                db.execute("INSERT INTO papers VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                           (paper["id"], json.dumps(paper, ensure_ascii=False)))
            db.execute("INSERT INTO runs VALUES (?, ?, ?)",
                       (result["id"], json.dumps(result, ensure_ascii=False), time.time()))

    def runs(self):
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM runs ORDER BY created DESC LIMIT 30").fetchall()
        return [{"id": r["id"], "topic": r["topic"], "count": len(r["papers"])} for r in map(lambda row: json.loads(row[0]), rows)]

    def get_run(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def favorite(self, paper_id):
        with self.connect() as db:
            if not db.execute("SELECT id FROM papers WHERE id=?", (paper_id,)).fetchone():
                raise KeyError(paper_id)
            db.execute("INSERT OR IGNORE INTO favorites VALUES (?, ?)", (paper_id, time.time()))

    def unfavorite(self, paper_id):
        with self.connect() as db:
            db.execute("DELETE FROM favorites WHERE id=?", (paper_id,))

    def favorites(self):
        with self.connect() as db:
            rows = db.execute("SELECT p.payload FROM favorites f JOIN papers p ON p.id=f.id ORDER BY f.created DESC").fetchall()
        return [self.enrich(json.loads(row[0])) for row in rows]

    def cached(self, key):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM cache WHERE key=? AND created>?", (key, time.time() - 3600)).fetchone()
        return [Paper.model_validate(p) for p in json.loads(row[0])] if row else None

    def cache(self, key, papers):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                       (key, json.dumps([p.model_dump() for p in papers], ensure_ascii=False), time.time()))

    def paper(self, paper_id):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM papers WHERE id=?", (paper_id,)).fetchone()
        return self.enrich(json.loads(row[0])) if row else None

    def put_paper(self, paper):
        payload = paper.model_dump() if isinstance(paper, Paper) else paper
        with self.connect() as db:
            db.execute("INSERT INTO papers VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (payload["id"], json.dumps(payload, ensure_ascii=False)))
        return self.paper(payload["id"])

    def enrich(self, paper):
        with self.connect() as db:
            meta = db.execute("SELECT payload FROM paper_meta WHERE id=?", (paper["id"],)).fetchone()
            doc = db.execute("SELECT payload FROM documents WHERE paper_id=?", (paper["id"],)).fetchone()
            fav = db.execute("SELECT id FROM favorites WHERE id=?", (paper["id"],)).fetchone()
        paper = dict(paper)
        paper["meta"] = json.loads(meta[0]) if meta else {"notes": "", "tags": [], "reading_status": "unread", "collection_id": ""}
        paper["document"] = json.loads(doc[0]) if doc else None
        paper["saved"] = bool(fav)
        return paper

    def update_meta(self, paper_id, meta):
        if self.paper(paper_id) is None:
            raise KeyError(paper_id)
        if meta.get("collection_id") and not any(c["id"] == meta["collection_id"] for c in self.collections()):
            raise ValueError("文献夹不存在")
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO paper_meta VALUES (?,?)", (paper_id, json.dumps(meta, ensure_ascii=False)))
        return self.paper(paper_id)

    def collections(self):
        with self.connect() as db:
            return [{"id": r[0], "name": r[1]} for r in db.execute("SELECT id,name FROM collections ORDER BY name")]

    def add_collection(self, name):
        name = name.strip()[:80]
        if not name:
            raise ValueError("请填写文献夹名称")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO collections VALUES (?,?)", (uuid.uuid4().hex, name))
        return self.collections()

    def save_document(self, paper_id, metadata, chunks):
        with self.connect() as db:
            db.execute("DELETE FROM chunks WHERE paper_id=?", (paper_id,))
            db.execute("INSERT OR REPLACE INTO documents VALUES (?,?)", (paper_id, json.dumps(metadata, ensure_ascii=False)))
            db.executemany("INSERT INTO chunks(id,paper_id,page,text) VALUES (?,?,?,?)",
                           [(c["id"], paper_id, c["page"], c["text"]) for c in chunks])

    def chunks(self, paper_ids):
        if not paper_ids:
            return []
        with self.connect() as db:
            rows = db.execute("SELECT id,paper_id,page,text,vector,profile FROM chunks WHERE paper_id IN (" + ",".join("?" for _ in paper_ids) + ") ORDER BY paper_id,page,rowid", paper_ids).fetchall()
        return [dict(zip(("id", "paper_id", "page", "text", "vector", "profile"), row)) for row in rows]

    def save_vectors(self, vectors, profile):
        with self.connect() as db:
            db.executemany("UPDATE chunks SET vector=?,profile=? WHERE id=?", [(json.dumps(v), profile, key) for key, v in vectors])

    def create_job(self, kind, payload):
        job_id, now = uuid.uuid4().hex, time.time()
        with self.connect() as db:
            db.execute("INSERT INTO jobs(id,kind,payload,status,created,updated) VALUES (?,?,?,'queued',?,?)",
                       (job_id, kind, json.dumps(payload, ensure_ascii=False), now, now))
        return self.job(job_id)

    def job(self, job_id):
        with self.connect() as db:
            row = db.execute("SELECT id,kind,payload,status,checkpoint,result,error,created,updated FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        result = dict(zip(("id", "kind", "payload", "status", "checkpoint", "result", "error", "created", "updated"), row))
        for key in ("payload", "checkpoint", "result"):
            result[key] = json.loads(result[key]) if result[key] else None
        return result

    def jobs(self):
        with self.connect() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM jobs ORDER BY created DESC LIMIT 60")]
        return [self.job(key) for key in ids]

    def job_summaries(self):
        with self.connect() as db:
            rows=db.execute('SELECT id,kind,payload,status,error,created,updated FROM jobs ORDER BY created DESC LIMIT 60').fetchall()
        result=[]
        for row in rows:
            item=dict(zip(('id','kind','payload','status','error','created','updated'),row))
            item['payload']=json.loads(item['payload'])
            result.append(item)
        return result

    def update_job(self, job_id, **fields):
        if set(fields) - {"status", "checkpoint", "result", "error"}:
            raise ValueError("Unsupported job update")
        values = [json.dumps(v, ensure_ascii=False) if k in {"checkpoint", "result"} else v for k, v in fields.items()]
        with self.connect() as db:
            db.execute("UPDATE jobs SET " + ",".join(k + "=?" for k in fields) + ",updated=? WHERE id=?", [*values, time.time(), job_id])

    def event(self, job_id, event):
        with self.connect() as db:
            db.execute("INSERT INTO job_events(job_id,payload) VALUES (?,?)", (job_id, json.dumps(event, ensure_ascii=False)))

    def events(self, job_id, after=0):
        with self.connect() as db:
            rows = db.execute("SELECT seq,payload FROM job_events WHERE job_id=? AND seq>? ORDER BY seq LIMIT 100", (job_id, after)).fetchall()
        return [{"seq": row[0], **json.loads(row[1])} for row in rows]

    def recover_jobs(self):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='interrupted',error='服务重启，已保留阶段结果，可继续任务',updated=? WHERE status IN ('running','queued')", (time.time(),))

    def add_conversation(self, paper_id, payload):
        with self.connect() as db:
            db.execute("INSERT INTO conversations VALUES (?,?,?,?)", (uuid.uuid4().hex, paper_id, json.dumps(payload, ensure_ascii=False), time.time()))

    def conversations(self, paper_id):
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM conversations WHERE paper_id=? ORDER BY created DESC LIMIT 20", (paper_id,)).fetchall()
        return [json.loads(row[0]) for row in reversed(rows)]

    def create_import(self, papers, warnings):
        key = uuid.uuid4().hex
        payload = {'papers':[p.model_dump() for p in papers],'warnings':warnings}
        with self.connect() as db:
            db.execute('DELETE FROM import_batches WHERE created<?',(time.time()-3600,))
            db.execute('INSERT INTO import_batches VALUES (?,?,?)',(key,json.dumps(payload,ensure_ascii=False),time.time()))
        return {'id':key,**payload}

    def commit_import(self, key, selected):
        from .retrieval import normalize_doi
        with self.connect() as db:
            row=db.execute('SELECT payload FROM import_batches WHERE id=? AND created>?',(key,time.time()-3600)).fetchone()
            if not row: raise ValueError('导入预览已过期，请重新解析')
            candidates=json.loads(row[0])['papers']
            if set(selected)-{p['id'] for p in candidates}: raise ValueError('选择的论文不属于本次预览')
            known=[json.loads(r[0]) for r in db.execute('SELECT payload FROM papers')]
            imported,duplicates,ids=0,0,[]
            norm=lambda s: re.sub(r'\W+','',s.casefold())
            for paper in candidates:
                if paper['id'] not in selected: continue
                def same(old):
                    if old['id']==paper['id']: return True
                    if old.get('doi') and paper.get('doi'): return normalize_doi(old['doi'])==normalize_doi(paper['doi'])
                    if old.get('arxiv_id') and paper.get('arxiv_id'): return old['arxiv_id']==paper['arxiv_id']
                    return bool(paper.get('year') and paper.get('authors') and old.get('authors') and old.get('year')==paper['year'] and norm(old['title'])==norm(paper['title']) and norm(old['authors'][0])==norm(paper['authors'][0]))
                existing=next((p for p in known if same(p)),None)
                if existing:
                    duplicates+=1
                    for name,value in paper.items():
                        if name != 'id' and not existing.get(name) and value: existing[name]=value
                    existing['sources']=list(dict.fromkeys(existing.get('sources',[])+paper.get('sources',[])))
                    existing['source_ids']=list(dict.fromkeys(existing.get('source_ids',[])+paper.get('source_ids',[])))
                    paper=existing
                else:
                    imported+=1;known.append(paper)
                db.execute('INSERT INTO papers VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',(paper['id'],json.dumps(paper,ensure_ascii=False)))
                db.execute('INSERT OR IGNORE INTO favorites VALUES (?,?)',(paper['id'],time.time()))
                ids.append(paper['id'])
        return {'imported':imported,'duplicates':duplicates,'paper_ids':list(dict.fromkeys(ids))}

    def bulk_update(self, ids, updates):
        if set(updates)-{'saved','reading_status','collection_id','tags'}: raise ValueError('不支持的批量字段')
        with self.connect() as db:
            for key in dict.fromkeys(ids):
                if not db.execute('SELECT id FROM papers WHERE id=?',(key,)).fetchone(): raise ValueError('部分论文不存在，未应用任何修改')
                if 'saved' in updates:
                    if updates['saved']: db.execute('INSERT OR IGNORE INTO favorites VALUES (?,?)',(key,time.time()))
                    else: db.execute('DELETE FROM favorites WHERE id=?',(key,))
                meta_row=db.execute('SELECT payload FROM paper_meta WHERE id=?',(key,)).fetchone()
                meta=json.loads(meta_row[0]) if meta_row else PaperMeta().model_dump()
                meta.update({k:v for k,v in updates.items() if k!='saved'})
                meta=PaperMeta.model_validate(meta).model_dump()
                if meta['collection_id'] and not db.execute('SELECT id FROM collections WHERE id=?',(meta['collection_id'],)).fetchone(): raise ValueError('文献夹不存在')
                db.execute('INSERT OR REPLACE INTO paper_meta VALUES (?,?)',(key,json.dumps(meta,ensure_ascii=False)))
        return {'updated':len(set(ids))}

    def rename_collection(self, key, name):
        name=name.strip()
        if not name or len(name)>80: raise ValueError('名称应为 1–80 个字符')
        with self.connect() as db:
            if not db.execute('SELECT id FROM collections WHERE id=?',(key,)).fetchone(): raise ValueError('文献夹不存在')
            try: db.execute('UPDATE collections SET name=? WHERE id=?',(name,key))
            except sqlite3.IntegrityError as exc: raise ValueError('文献夹名称已存在') from exc
        return self.collections()


def bibtex(papers):
    def escape(value):
        return "".join({"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "%": r"\%",
                        "&": r"\&", "_": r"\_", "#": r"\#", "$": r"\$", "~": r"\~{}", "^": r"\^{}"}.get(c, c)
                       for c in str(value).replace("\n", " ").replace("\r", " "))
    entries = []
    for item in papers:
        paper = Paper.model_validate(item)
        fields = {"title": paper.title, "author": " and ".join(paper.authors), "year": paper.year,
                  "doi": paper.doi, "url": paper.url}
        if paper.arxiv_id:
            fields.update({"eprint": paper.arxiv_id, "archivePrefix": "arXiv"})
        # 元数据未明确发表类型，使用 misc，不把预印本伪装为期刊文章。
        key = "paper_" + re.sub(r"\W", "", paper.id)
        body = ",\n".join(f"  {k} = {{{escape(v)}}}" for k, v in fields.items() if v)
        entries.append(f"@misc{{{key},\n{body}\n}}")
    return "\n\n".join(entries)
