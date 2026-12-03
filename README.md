# Paperdesk 文献工作台

面向个人使用的文献检索、全文阅读和调研整理应用。输入研究需求，检索真实学术来源，选定论文后导入正文，进行带证据的问答与调研。前端使用 Vue 3、Vue Router 和 Vite，提供双栏阅读、文献管理和响应式移动布局，后端保持 FastAPI + SQLite。

**快速开始。** 安装 Python 3.12，在 Windows PowerShell 运行 `./start.ps1`，然后打开 [本地工作台](http://127.0.0.1:8060/)。用英文关键词和 BM25 可以开始检索。需要全文问答或调研报告时，在「模型与数据源」配置兼容的生成 API，或准备本地 Qwen 模型。

**代码和实验。** `paperdesk/` 是 FastAPI 后端，`frontend/` 是 Vue 源码，`static/` 是已构建的前端文件，`tests/` 是自动化测试。`scripts/` 包含训练、评测和数据构建脚本，`datasets/` 包含 Qwen 查询规划样本，`artifacts/` 包含离线评测结果。运行时文献、数据库和本地模型由自己放入 `data/`。

## Vue 前端与启动方式

仓库已包含 `static/` 生产构建文件。日常使用继续运行 `./start.ps1` 并打开 [http://127.0.0.1:8060/](http://127.0.0.1:8060/)，无需先启动 Node 服务。已有本地 GPU 环境的用户也可以继续使用自己的 `start-local.ps1`。界面仍读写原来的 SQLite 文献、任务和笔记，以及 `config.local.json` 模型配置。

- **文献检索**：多源选择、英文检索词、年份、排除词、开放获取、BM25 / 混合排序 / 精排、计划预览和检索过程。
- **文献库与阅读**：收藏、搜索与阅读状态筛选、批量整理、文献夹、论文对照；内置 PDF 原文阅读器、带页码的全文片段、证据问答和保留草稿的阅读笔记。
- **任务与报告**：后台进度、执行记录、失败提示、取消与继续、重新运行、引用定位、Markdown 报告导出。
- **工具与设置**：PDF / 正文 / DOI / 引用文件导入，多格式导出、工作区备份，独立的在线 API / 本地问答模型选择。

推荐组合是在「模型与数据源」选择「在线 API」，点击 DeepSeek 快捷填写并提供自己的密钥；阅读和报告模型留空即可跟随默认模型。检测到本地 Qwen 文件后，检索规划会优先使用本地微调模型，此选择独立于问答与报告。保存后新建任务生效，已有结果可在任务详情重新运行。模型和密钥不随前端升级自动安装或填写。

修改界面时，安装 Node.js 22.12+（推荐 24 LTS），执行：

```powershell
cd D:\A-project\Paperdesk\frontend
npm ci
npm run dev
```

同时启动后端。开发页面地址为 [http://127.0.0.1:5173/static/](http://127.0.0.1:5173/static/)，`/api` 会代理到 8060。完成开发后运行 `npm run build`，构建结果写入 `static/`；刷新 8060 页面即可使用。也可在项目根目录运行 `./start.ps1 -BuildFrontend` 一次完成构建和启动。不要直接编辑 `static/app.js`，下一次构建会覆盖它。

Vue 页面位于 `frontend/src/views/`，阅读、引用和弹窗组件位于 `frontend/src/components/`，接口请求和共享状态位于 `frontend/src/store.js`。基础布局和交互样式位于 `frontend/src/style.css`，当前浅灰与蓝色界面的配色、排版和密度由 `frontend/src/appearance.css` 统一管理。使用哈希路由，刷新任务或设置页面不会产生后端路由 404。保留 `frontend/package-lock.json` 和 `static/`，不上传 `node_modules/`、密钥、数据库或本地模型。

### 前端回归验证

```powershell
cd D:\A-project\Paperdesk\frontend
npm ci
npm run test:e2e
```

Playwright 会先构建前端，再在 8062 启动 `tests/frontend_server.py`。该服务使用 `data/frontend-e2e/` 下独立的测试库，学术搜索和模型输出为测试替身；PDF 解析、文献存储、笔记、任务执行和导出走实际后端。不会调用真实 API 或加载 GPU 模型，不会改写个人工作区。Windows 默认使用已安装的 Edge；其他平台先执行 `npx playwright install chromium`。可通过 `PAPERDESK_TEST_PYTHON` 指定已安装后端依赖的 Python 路径。

测试覆盖检索与历史、草稿和持久化笔记、问答与证据定位、论文对照与报告、PDF / 正文 / 引用导入、文献夹、模型切换及移动布局。PDF 阅读器另验证实际页面与中文文本渲染、目录跳转、缩放旋转、搜索高亮、阅读进度、引用页码跳转、加载重试和无文本 PDF 导入。结果和截图保存到 `frontend/test-results/`，已从版本控制排除。`npm run format` 用于格式化前端源码。

### 在系统内阅读 PDF

在「我的文献」选择一篇论文，导入 PDF 全文后点击详情面板的「阅读 PDF」。原始页面在系统内打开，保留图表、公式与双栏排版。可使用上一页 / 下一页、输入页码、文档目录或页码列表导航；工具栏支持缩放、适应宽度、适应整页、旋转、最大化与下载。`Ctrl / ⌘ F` 打开文内查找，搜索结果会在页面中高亮。含文本层的 PDF 支持文字选择与复制。

「全文」仍提供用于证据问答的正文片段，片段旁的「PDF 第 N 页」可以直接定位到原文页面。问答与报告的原文证据中也会显示对应 PDF 页的入口。关闭阅读器后返回之前的工作界面；下次打开同一文献会恢复该浏览器保存的阅读页码，明确的引用跳页优先于阅读进度。

扫描件或未提取到足够文字的 PDF 会保留原文件供阅读，并显示正文不足的提示；系统不会为这类文件虚构可检索片段。需要全文问答时先进行 OCR 或补充正文。原有因文本不足而失败的导入任务可在更新服务后继续执行。加密 PDF 仍按现有导入规则要求先提供可解析的副本。

阅读器基于 [PDF.js](https://mozilla.github.io/pdf.js/)，仅打开时加载。Worker、字符映射、字体与图像解码器随 `static/` 一起部署，不依赖外部 CDN；`npm run build` 和 `npm run dev` 会自动准备这些资源。源码位于 `frontend/src/components/PdfReader.vue` 和 `frontend/src/pdf-reader.css`。生成目录 `frontend/public/pdfjs/` 已忽略，构建结果 `static/pdfjs/` 需要随发布文件保留。

## 论文检索排序

在“更多条件 → 相关性排序”选择 BM25、混合排序或精排。默认使用 BM25。混合排序用 BGE 编码英文检索式和候选论文的标题与摘要，以余弦相似度排序，再和 BM25 名次做 RRF 融合。精排用 Cross-Encoder 对混合排序前 30 篇的「检索式、论文」逐对打分。两条检索式取最高语义得分。

排序作用于学术 API 返回、去重和过滤后的候选。中文主题可使用现有模型规划生成英文检索式，也可手动填写英文检索词。向量模型失败时回退 BM25，精排模型失败时保留混合排序。检索过程会显示实际使用的策略。

用 `./start.ps1 -SemanticSearch` 安装可选依赖并启动。首次使用需要下载 [BGE-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) 和 [MiniLM-L6 Cross-Encoder](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) 的权重。模型缓存后可离线执行排序。

### 排序消融评测

下载并解压 [BEIR SciFact](https://github.com/beir-cellar/beir/wiki/Datasets-available) 至 `data/benchmarks/scifact`，运行：

```powershell
.\.paperdesk-venv\Scripts\python.exe scripts/benchmark_search.py --dataset data/benchmarks/scifact --output data/benchmarks/scifact-search-benchmark.json
```

三组使用同一份论文摘要语料和官方测试集标注，逐查询计算 Precision@5、Recall@10、MRR@10 和 nDCG@10，再取宏平均。评测仅覆盖英文科学陈述的摘要检索。每条查询的排序耗时使用预编码语料，实时检索另外包含候选摘要编码和学术 API 请求。

在 5,183 篇摘要与 300 条官方测试查询上，得到以下结果。耗时在 RTX 3060 Laptop GPU 上测得。

| 策略 | Precision@5 | Recall@10 | MRR@10 | nDCG@10 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 15.73% | 79.08% | 0.6409 | 0.6727 | 21.48 ms |
| BM25 + BGE / RRF | 16.73% | 83.46% | 0.6859 | 0.7170 | 91.59 ms |
| 混合排序 + MiniLM 精排 | 16.40% | 83.01% | 0.6619 | 0.6955 | 999.47 ms |

这次实验中，混合排序的四项质量指标均最高。精排保留为可选策略，BM25 可在缺少模型依赖时直接使用。[原始结果和数据指纹](artifacts/scifact-search-benchmark.json)

### 本地微调 BGE

用 SciFact 的 `qrels/train.tsv` 按查询划分训练和验证。先剔除在查询目录中重复的训练查询文本，避免相同文本跨集合出现。每条训练样本包含查询、官方标注的正例，以及从 BM25 前 20 个未标为相关的候选里抽取的困难负例。部分未标注候选可能实际相关。训练用 Multiple Negatives Ranking Loss，按验证损失选择 checkpoint，官方 `qrels/test.tsv` 用于最终评测。

安装训练依赖，并确认所用 Python 环境的 PyTorch 能识别 CUDA。以下命令也可以用已安装依赖的 CUDA 环境执行。首次加载基础权重后可设置 `HF_HUB_OFFLINE=1`，在离线环境中训练。

```powershell
$python = ".\.paperdesk-venv\Scripts\python.exe"
& $python -m pip install -r requirements-search.txt "sentence-transformers[train]==6.1.0"
& $python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
& $python scripts/train_bge.py --dataset data/benchmarks/scifact --output data/models/bge-scifact
& $python scripts/benchmark_search.py --dataset data/benchmarks/scifact --embedding-path data/models/bge-scifact/model --skip-rerank --output data/benchmarks/scifact-bge-finetuned.json
```

如遇显存不足，可将训练命令的 `--batch-size` 降为 4。重新训练时请选择新的输出目录。若要在工作台试用微调权重，先停止旧服务，然后在同一个 PowerShell 窗口设置路径并启动。在“更多条件”中选择“BM25 + BGE 混合排序”即可使用。

```powershell
$env:PAPERDESK_EMBEDDING_PATH = (Resolve-Path data/models/bge-scifact/model).Path
./start.ps1 -SemanticSearch
```

本地 RTX 3060 训练使用 723 条查询构造 825 个三元组，另留 80 条查询验证。FP16、batch size 8 训练 2 轮约 3 分钟。在相同的 300 条 SciFact 官方测试查询上，保持 BM25 和 RRF 一致，仅替换 BGE 权重后，混合排序的 nDCG@10 从 0.7170 到 0.7391，Recall@10 从 83.46% 到 87.28%，Precision@5 从 16.73% 到 17.93%。这组结果针对英文科学陈述和摘要语料。[微调评测原始结果](artifacts/scifact-bge-finetuned.json)
