"""Consistent SQLite snapshot with referenced fulltexts; credentials excluded."""
import json
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path


def create_backup(store):
    folder=Path(tempfile.mkdtemp(prefix='paperdesk-backup-'))
    snapshot=folder/'paperdesk.sqlite3'
    try:
        with closing(sqlite3.connect(store.path)) as source, closing(sqlite3.connect(snapshot)) as target:
            source.backup(target)
        with closing(sqlite3.connect(snapshot)) as db:
            rows=db.execute('SELECT paper_id,payload FROM documents').fetchall()
        manifest={'format':'paperdesk-backup-v1','documents':[],'missing':[],'credentials_included':False}
        files=[];size=snapshot.stat().st_size
        root=(store.path.parent/'documents').resolve()
        for key,payload in rows:
            doc=json.loads(payload);path=Path(doc['path']).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                manifest['missing'].append(key);continue
            size+=path.stat().st_size
            if size>256*1024*1024: raise ValueError('备份超过 256 MB，请停止服务后直接备份整个 data 文件夹')
            relative='documents/'+path.name
            files.append((path,relative))
            manifest['documents'].append({'paper_id':key,'archive_path':relative,'original_path':doc['path']})
        archive=folder/'paperdesk-backup.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
            z.write(snapshot,'paperdesk.sqlite3')
            for path,relative in dict(files).items(): z.write(path,relative)
            z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            z.writestr('RESTORE.txt','Use scripts/restore_backup.py ARCHIVE --target NEW_EMPTY_DATA_DIRECTORY.\nDo not overwrite an active workspace. Model keys are not included.\nMissing documents, if any, are listed in manifest.json.\n')
        return archive,folder
    except Exception:
        import shutil
        shutil.rmtree(folder)
        raise
