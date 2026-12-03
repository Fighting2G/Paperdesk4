import asyncio
import json
import shutil
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field

from .library_tools import resolve_identifier, parse_bibliography, csl_json, reading_markdown, comparison_markdown
from .backup import create_backup


class IdentifierInput(BaseModel):
    value: str=Field(min_length=3,max_length=500)


class BibliographyInput(BaseModel):
    text: str=Field(min_length=10,max_length=2000000)
    format: Literal['bib','ris']


class Selection(BaseModel):
    paper_ids: list[str]=Field(min_length=1,max_length=200)


class BulkInput(Selection):
    saved: bool | None=None
    reading_status: Literal['unread','reading','read'] | None=None
    collection_id: str | None=None
    tags: list[str] | None=Field(default=None,max_length=20)


def tools_router(store):
    router=APIRouter(prefix='/api/tools')

    @router.post('/resolve')
    async def resolve(request:IdentifierInput):
        try:
            paper=await asyncio.wait_for(resolve_identifier(request.value),timeout=45)
            return store.create_import([paper],[])
        except ValueError as exc: raise HTTPException(422,str(exc))
        except (httpx.HTTPError,TimeoutError): raise HTTPException(502,'学术来源暂时不可用，请稍后重试；也可以使用引用文件导入')

    @router.post('/bibliography/preview')
    async def preview(request:BibliographyInput):
        try:
            papers,warnings=await asyncio.to_thread(parse_bibliography,request.text,request.format)
            return store.create_import(papers,warnings)
        except ValueError as exc: raise HTTPException(422,str(exc))

    @router.post('/imports/{key}/commit')
    def commit(key:str,request:Selection):
        try: return store.commit_import(key,request.paper_ids)
        except ValueError as exc: raise HTTPException(422,str(exc))

    @router.post('/bulk')
    def bulk(request:BulkInput):
        changes=request.model_dump(exclude_none=True,exclude={'paper_ids'})
        if not changes: raise HTTPException(422,'请选择要应用的操作')
        try: return store.bulk_update(request.paper_ids,changes)
        except ValueError as exc: raise HTTPException(422,str(exc))

    @router.patch('/collections/{key}')
    def rename(key:str,request:dict[str,str]):
        try: return store.rename_collection(key,request.get('name',''))
        except ValueError as exc: raise HTTPException(422,str(exc))

    @router.get('/csl')
    def csl(ids:str=''):
        papers=[store.paper(key) for key in ids.split(',')[:200] if key] if ids else store.favorites()
        if not all(papers): raise HTTPException(404,'文献不存在')
        return Response(json.dumps(csl_json(papers),ensure_ascii=False,indent=2),media_type='application/json',
            headers={'Content-Disposition':'attachment; filename="paperdesk-csl.json"'})

    @router.get('/backup')
    async def backup():
        try: archive,folder=await asyncio.to_thread(create_backup,store)
        except ValueError as exc: raise HTTPException(422,str(exc))
        return FileResponse(archive,filename='paperdesk-backup.zip',media_type='application/zip',background=BackgroundTask(shutil.rmtree,folder))

    @router.get('/reading-list')
    def reading_list(ids:str=''):
        papers=[store.paper(key) for key in dict.fromkeys(ids.split(',')) if key] if ids else store.favorites()
        if not papers or not all(papers): raise HTTPException(422,'请选择存在的论文，或先收藏文献')
        if len(papers)>200: raise HTTPException(422,'每次最多导出 200 篇')
        return Response(reading_markdown(papers),media_type='text/markdown; charset=utf-8',headers={'Content-Disposition':'attachment; filename="paperdesk-reading-list.md"'})

    @router.get('/comparison')
    def comparison(ids:str=''):
        keys=list(dict.fromkeys(k for k in ids.split(',') if k))
        if not 2<=len(keys)<=12: raise HTTPException(422,'对照表需要选择 2–12 篇论文')
        papers=[store.paper(key) for key in keys]
        if not all(papers): raise HTTPException(404,'部分论文不存在')
        return Response(comparison_markdown(papers),media_type='text/markdown; charset=utf-8',headers={'Content-Disposition':'attachment; filename="paperdesk-comparison.md"'})

    return router
