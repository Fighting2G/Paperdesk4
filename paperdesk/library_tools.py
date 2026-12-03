"""Identifier lookup and bibliography interchange. External metadata stays untrusted."""
import html
import re
from urllib.parse import quote, urlparse

import bibtexparser
import httpx
import rispy

from .models import Paper
from .retrieval import normalize_doi, stable_id, safe_url, lookup_arxiv, fetch


def identifier(value):
    value = value.strip()
    doi = normalize_doi(value)
    if re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        return "doi", doi
    if value.startswith(('http://', 'https://')):
        parsed = urlparse(value)
        if parsed.hostname not in {'arxiv.org', 'www.arxiv.org', 'export.arxiv.org'}:
            raise ValueError('请粘贴 DOI、doi.org 链接或 arXiv 编号/链接')
        value = re.sub(r'^/(abs|pdf)/', '', parsed.path).removesuffix('.pdf')
    value = re.sub(r'^arxiv:\s*', '', value, flags=re.I)
    if re.fullmatch(r'(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?', value):
        return 'arxiv', re.sub(r'v\d+$','',value)
    raise ValueError('未识别编号。示例：10.18653/v1/2024.eacl-demo.16 或 2309.15217')


def plain(value):
    return html.unescape(re.sub(r'<[^>]+>', ' ', str(value or ''))).strip()


def crossref_paper(item):
    doi = normalize_doi(item.get('DOI', ''))
    title = plain((item.get('title') or [''])[0])
    if not doi or not title:
        raise ValueError('来源未返回完整的标题与 DOI')
    dates = item.get('published') or item.get('issued') or {}
    parts = dates.get('date-parts') or [[]]
    year = parts[0][0] if parts and parts[0] else None
    return Paper(id=stable_id('doi:'+doi),title=title,doi=doi,year=year,
        authors=[(' '.join(filter(None,[a.get('given'),a.get('family')])) or a.get('name','')) for a in item.get('author',[])],
        abstract=plain(item.get('abstract')),url='https://doi.org/'+doi,
        venue=plain((item.get('container-title') or [''])[0]),publication_type=item.get('type',''),
        citation_count=item.get('is-referenced-by-count'),sources=['crossref'],source_ids=['doi:'+doi])


async def resolve_identifier(value):
    kind, key = identifier(value)
    async with httpx.AsyncClient(timeout=20,headers={'User-Agent':'Paperdesk/0.3'}) as client:
        if kind == 'arxiv':
            paper = await lookup_arxiv(client,key)
            if paper is None:
                raise ValueError('arXiv 未找到该编号')
            return paper
        try:
            response = await fetch(client,'https://api.crossref.org/works/'+quote(key,safe=''))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError('Crossref 未收录该 DOI，请核对编号或导入引用文件') from exc
            raise
        return crossref_paper(response.json()['message'])


def parse_bibliography(text, format):
    if len(text.encode('utf-8')) > 2*1024*1024:
        raise ValueError('引用文件最大 2 MB')
    warnings, items = [], []
    if format == 'bib':
        library = bibtexparser.parse_string(text)
        if library.failed_blocks:
            warnings.append(f'{len(library.failed_blocks)} 个条目格式有误，未导入；请核对源文件')
        for entry in library.entries:
            fields = {k.lower(): f.value for k,f in entry.fields_dict.items()}
            items.append({'title':fields.get('title',''),'authors':re.split(r'\s+and\s+',fields.get('author','')),
                'year':fields.get('year',''),'doi':fields.get('doi',''),'url':fields.get('url',''),
                'abstract':fields.get('abstract',''),'venue':fields.get('journal') or fields.get('booktitle',''),
                'type':entry.entry_type,'arxiv':fields.get('eprint','') if fields.get('archiveprefix','').lower()=='arxiv' else ''})
    elif format == 'ris':
        try:
            entries = rispy.loads(text)
        except Exception as exc:
            raise ValueError('RIS 格式无效，请检查 TY / ER 条目边界') from exc
        for e in entries:
            items.append({'title':e.get('title') or e.get('primary_title',''),'authors':e.get('authors',[]),
                'year':e.get('year') or e.get('publication_year',''),'doi':e.get('doi',''),
                'url':e.get('url') or next(iter(e.get('urls',[])),''),'abstract':e.get('abstract',''),
                'venue':e.get('journal_name') or e.get('secondary_title',''),'type':e.get('type_of_reference','')})
    else:
        raise ValueError('支持 .bib 和 .ris 引用文件')
    if len(items)>200:
        raise ValueError('每次最多导入 200 篇，请拆分文件')
    papers = []
    for number,item in enumerate(items,1):
        title = plain(item['title']).replace('{','').replace('}','').strip()
        if not title:
            warnings.append(f'第 {number} 条缺少标题，已跳过')
            continue
        doi = normalize_doi(item['doi'])
        arxiv = item.get('arxiv','')
        if arxiv:
            try: _,arxiv = identifier(arxiv)
            except ValueError: arxiv=''
        match = re.search(r'\b(18\d{2}|19\d{2}|20\d{2}|2100)\b',str(item['year']))
        year = int(match[0]) if match else None
        authors = [plain(a).strip('{} ') for a in item['authors'] if plain(a)]
        unique = 'doi:'+doi if doi else 'arxiv:'+arxiv if arxiv else 'bib:'+title.casefold()+str(year)+'|'.join(authors)
        papers.append(Paper(id=stable_id(unique),title=title,doi=doi,arxiv_id=arxiv,authors=authors,year=year,
            abstract=plain(item['abstract']),url=safe_url(item['url']) or ('https://doi.org/'+doi if doi else ''),
            venue=plain(item['venue']),publication_type=item['type'],sources=['bibliography']))
    if not papers:
        raise ValueError('没有找到带标题的有效文献，请核对文件格式')
    return papers,warnings


def csl_json(papers):
    types={'journal-article':'article-journal','article':'article-journal','JOUR':'article-journal','proceedings-article':'paper-conference','inproceedings':'paper-conference','book':'book','BOOK':'book'}
    result=[]
    for p in papers:
        item={'id':p['id'],'type':types.get(p.get('publication_type'),'article'),'title':p['title'],
              'author':[{'literal':a} for a in p.get('authors',[])],'DOI':p.get('doi',''),'URL':p.get('url',''),'container-title':p.get('venue','')}
        if p.get('year'):item['issued']={'date-parts':[[p['year']]]}
        result.append(item)
    return result


def reading_markdown(papers):
    labels={'unread':'未读','reading':'阅读中','read':'已读'}
    lines=['# Paperdesk 阅读清单','',f'共 {len(papers)} 篇文献。','']
    for p in papers:
        meta=p.get('meta') or {}
        lines.extend(['## '+p['title'],'','; '.join(p.get('authors',[])),'',
            f"年份：{p.get('year') or '未提供'} · {labels.get(meta.get('reading_status'),'未读')}",'',
            '来源：'+(p.get('url') or '本地导入'),'DOI：'+(p.get('doi') or '未提供'),
            '标签：'+(', '.join(meta.get('tags',[])) or '—'),'','### 阅读笔记','',meta.get('notes') or '尚无笔记',
            '','### 摘要','',p.get('abstract') or '未提供',''])
    return '\n'.join(lines)


def comparison_markdown(papers):
    def cell(value):return html.escape(str(value),quote=False).replace('|',r'\|').replace('\r','').replace('\n','<br>')
    fields=[('年份',lambda p:p.get('year') or '未提供'),('作者',lambda p:'; '.join(p.get('authors',[])) or '未提供'),
        ('发表来源',lambda p:p.get('venue') or '未提供'),('引用次数',lambda p:p.get('citation_count') if p.get('citation_count') is not None else '未提供'),
        ('资料范围',lambda p:'已导入全文片段' if p.get('document') else '仅摘要' if p.get('abstract') else '仅元数据'),
        ('摘要',lambda p:p.get('abstract') or '未提供'),('阅读笔记',lambda p:(p.get('meta') or {}).get('notes') or '尚无笔记'),
        ('来源',lambda p:p.get('url') or '本地导入')]
    rows=[['对照项']+[p['title'] for p in papers],['---']*(len(papers)+1)]
    rows.extend([[label]+[fn(p) for p in papers] for label,fn in fields])
    return '# 论文对照\n\n'+'\n'.join('| '+' | '.join(map(cell,row))+' |' for row in rows)
