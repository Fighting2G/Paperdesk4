"""Restore a Paperdesk backup into a NEW, EMPTY data directory."""
import argparse
import json
import hashlib
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath


def restore(archive, target):
    target=Path(target).resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError('恢复目录必须为空；不会覆盖现有工作区')
    with zipfile.ZipFile(archive) as z:
        infos=z.infolist();names=[i.filename for i in infos]
        if len(names)!=len(set(names)) or len(names)>5000: raise ValueError('备份目录无效')
        if sum(i.file_size for i in infos)>300*1024*1024: raise ValueError('解压内容超过限制')
        allowed={'paperdesk.sqlite3','manifest.json','RESTORE.txt'}
        for name in names:
            path=PurePosixPath(name)
            if '\\' in name or ':' in name or path.is_absolute() or '..' in path.parts:
                raise ValueError('备份包含不安全路径')
            if name not in allowed and not (len(path.parts)==2 and path.parts[0]=='documents'):
                raise ValueError('备份包含未知文件')
        manifest=json.loads(z.read('manifest.json'))
        if manifest.get('format')!='paperdesk-backup-v1': raise ValueError('不支持的备份格式')
        mappings={}
        for doc in manifest['documents']:
            name=doc['archive_path']
            if name not in names or not name.startswith('documents/'):
                raise ValueError('备份清单与附件不匹配')
            mappings[doc['paper_id']]=str(target/name)
        target.mkdir(parents=True,exist_ok=True)
        for info in infos:
            if info.filename in {'manifest.json','RESTORE.txt'}: continue
            destination=target/info.filename
            destination.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as source,destination.open('xb') as output:
                while chunk:=source.read(1024*1024): output.write(chunk)
    dbpath=target/'paperdesk.sqlite3'
    with closing(sqlite3.connect(dbpath)) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('备份数据库完整性检查失败')
        for key,payload in db.execute('SELECT paper_id,payload FROM documents').fetchall():
            doc=json.loads(payload)
            safe_key=hashlib.sha256(key.encode()).hexdigest()
            doc['path']=mappings.get(key,str(target/'missing'/(safe_key+'.unavailable')))
            if key not in mappings: doc['status']='missing'
            db.execute('UPDATE documents SET payload=? WHERE paper_id=?',(json.dumps(doc,ensure_ascii=False),key))
        for key,payload,status in db.execute("SELECT id,payload,status FROM jobs WHERE kind='ingest'").fetchall():
            data=json.loads(payload);paper_id=data.get('paper_id')
            if paper_id in mappings: data['path']=mappings[paper_id]
            elif 'path' in data: data['path']=str(target/'documents'/('pending-'+hashlib.sha256(key.encode()).hexdigest()+'.pdf'))
            db.execute('UPDATE jobs SET payload=? WHERE id=?',(json.dumps(data,ensure_ascii=False),key))
        db.execute("UPDATE jobs SET status='interrupted',error='由备份恢复，请核对配置后继续' WHERE status IN ('queued','running')")
        db.execute('DELETE FROM import_batches')
        db.commit()
    return dbpath


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--target',type=Path,required=True)
    args=parser.parse_args()
    try: print(restore(args.archive,args.target))
    except (ValueError,KeyError,zipfile.BadZipFile) as exc: parser.exit(1,str(exc)+'\n')
