"""带页码的 PDF/文本入库。文件与数据库中的记录分开保存。"""
import asyncio
import hashlib
import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from pypdf import PdfReader

MAX_BYTES = 20 * 1024 * 1024


def chunk_pages(paper_id, pages, size=1600, overlap=200):
    result = []
    for page, text in pages:
        text = re.sub(r"[ \t]+", " ", text).strip()
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                boundary = text.rfind("\n", start + size // 2, end)
                if boundary > start:
                    end = boundary
            snippet = text[start:end].strip()
            if len(snippet) >= 20:
                key = hashlib.sha256(f"{paper_id}:{page}:{start}:{snippet}".encode()).hexdigest()[:20]
                result.append({"id": key, "paper_id": paper_id, "page": page, "text": snippet})
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)
    return result


def parse_document(path, paper_id, filename, *, allow_image_only=False):
    """Extract evidence text; optionally preserve a readable PDF with no text index."""
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("文件超过 20 MB 限制")
    if filename.lower().endswith(".pdf"):
        with path.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ValueError("文件内容不是有效的 PDF")
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF 已加密，请先使用可阅读的副本")
        total = len(reader.pages)
        pages = [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages[:200])]
        partial = total > 200
    else:
        text = path.read_text(encoding="utf-8-sig")
        if len(text) > 1500000:
            raise ValueError("文本过长，请拆分为单篇论文")
        pages, total, partial = [(None, text)], 1, False
    insufficient_text = sum(len(text.strip()) for _, text in pages) < 40
    image_only = insufficient_text and filename.lower().endswith('.pdf') and allow_image_only
    if insufficient_text and not image_only:
        raise ValueError("未提取到足够文本。扫描件需要先 OCR，当前解析器不会臆造内容")
    chunks = [] if image_only else chunk_pages(paper_id, pages)
    if len(chunks) > 2000:
        raise ValueError("文本分块过多，请缩小文档范围")
    metadata = {"filename": filename, "path": str(path.resolve()), "pages": total,
                "parsed_pages": len(pages), "partial": partial, "chunk_count": len(chunks),
                "characters": sum(len(text) for _, text in pages),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "status": "image_only" if image_only else "ready"}
    if image_only:
        metadata['warning'] = 'PDF 原文已保存，可直接阅读。未提取到足够文字，全文问答需要先进行 OCR 或补充正文。'
    return metadata, chunks


async def check_download_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("全文链接无效")
    if parsed.port not in {None, 80, 443}:
        raise ValueError("全文链接使用了不支持的端口")
    addresses = await asyncio.to_thread(socket.getaddrinfo, parsed.hostname, parsed.port or 443)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("全文下载只允许公开网络地址")


async def download_pdf(url, target):
    # 仅从论文元数据给出的链接下载；每次重定向重新检查目标，限制大小。
    async with httpx.AsyncClient(timeout=40, follow_redirects=False) as client:
        for _ in range(5):
            await check_download_url(url)
            async with client.stream("GET", url, headers={"User-Agent": "Paperdesk/0.2"}) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                response.raise_for_status()
                chunks, size = [], 0
                async for data in response.aiter_bytes():
                    size += len(data)
                    if size > MAX_BYTES:
                        raise ValueError("全文超过 20 MB，请下载后自行处理")
                    chunks.append(data)
                content = b"".join(chunks)
                if not content.startswith(b"%PDF-"):
                    raise ValueError("来源返回的内容不是 PDF，可手动导入全文")
                Path(target).write_bytes(content)
                return
    raise ValueError("全文链接重定向次数过多")
