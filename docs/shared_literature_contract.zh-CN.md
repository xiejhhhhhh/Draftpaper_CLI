# Core / Learn 共享文献接入手册

状态：2026-10-18，本地候选合同；不是正式发布或完整 Learn 联合验收通过声明。[English](shared_literature_contract.md)

## 独立 CLI 与可选消费者

Draftpaper-loop（Core）是独立安装、运行和发布的 CLI，不依赖 Draftpaper_learn 的私有包、服务、许可证或目录。未安装或关闭 Learn 时，Core 自身的文献获取、导入、解析、评分、基础分析、独立审阅页及科研证据流程仍须可用；各功能原有的依赖、授权和证据门禁保持不变。

依赖方向是可选 Learn adapter 调用 Core 的公共合同，而不是 Core 导入或调用 Learn。共享不要求用户安装 Learn，也不把 Learn 的迁移或教学验收变成 Core 的启动条件。Core 独立发布按公共功能及公共合同验收；真实 Learn 联合验收另行记录，未完成时不得声称联合功能已就绪，但不单独阻塞已满足自身放行条件的 Core。完整跨产品方案仍须完成原有联合 DoD，不能以独立发布代替。

本地候选已验证两个隔离环境：Core 不含 Learn 包，私有消费端也未安装 Core 包，仅通过明确选择的 Core Python 调用 CLI。2026-10-18 Core 候选 `3F4369FD…` 的 1,780 个打包文件在独立安装验收前后均与源码一致，声明依赖安装、13 类 schema、295 条命令和三学科离线流程通过；此前另以固定私有 wheel 验证登记、一次解析、重复复用与默认读取切换，原文件及 Core 元数据保留，材料就绪不提升旧解读或科学确认。各项证明只对应各自已测的源码快照和具体版本组合，不是全量私有运行时、全部平台或完整 DoD 的放行证明。私有验收不是 Core 安装的前置步骤。

候选 `3F4369FD…` 已包含命令内归属、观察范围撤销与保留命名空间处理；旧 `BD83C26E…` 仅保留历史证明范围。当前本地安装验收仍不替代全量、跨平台、视觉或可选联合验收。

## 所有权与版本

### 命令内归属与失败恢复

Core 的受管理原子写入和受锁 JSONL 追加记录实际写前内容与成功写后状态；共享不意味着 Core 可以还原整棵项目树。写前目标与本命令已知状态不符时拒绝覆盖。发生写入边界拒绝时，只有当前仍匹配的已归属输出可以恢复；作者编辑、删除及未登记子进程输出原位保留，列入 `preserved_unattributed`，事务保持未提交并返回非零状态。

正常子进程结果仍走原有验证与证据登记流程，不因缺少回滚归属就自动拒绝。只有需要恢复时，不确定归属才不能用旧快照覆盖当前内容。遇到 `rollback_incomplete` 应先保留材料、查看 CLI 回执及 `doctor`，逐项核对后再决定后续操作；不得盲目还原、重跑或重新接纳证据基线。

内容备份默认总预算 64 MiB、单文件上限 8 MiB，与 PDF 附件读取预算分别计算。预算不足、不明归属及当前状态不匹配都不能报告完整恢复。此机制是命令内观察，不是 OS 沙箱、跨进程原子 CAS 或跨崩溃持久化恢复；仍需沿用领域事务和科学证据门禁。

备份上限不是合法产物的大小上限。已知受管理替换输出按实际写入长度有界分块核验，后续替换仍比较其已核验内容，不能将自己的大文件误认成外部编辑；普通基线扫描和备份预算不扩大。没有旧内容备份时仍不能声称完整恢复，无法核验的追加也不会取得替换权限。

整体文献确认包复用当前有效的 AI 准入决定，仅要求用户纠正异议并核查整体集合；缺失判断交给 Agent，不要求逐篇重判。无 DOI 文献在已核验书目合同与 Core 主账之间按唯一 citation key 关联，保留双方原身份，不能借关联绕过原回执、身份或角色门禁。独立书目写入同样发布完整文献提交。

备份只在受管理写入意图出现时按需捕获，不在每次命令开始时复制项目内全部小文件。观察范围退出后，之前复制的上下文同样失去归属权限。超出内容核验范围的重复追加可保留仅供追加的连续性，但不获得替换或回滚权限。Core 对保留的 `guidance/`、`guidance_reviews/` 变化只观察元数据，单独报告，不认作自己的产物，也不通过受管理写入覆盖。历史扩展输出 glob 不授予 Core 写入权限；其他越界变化仍被拒绝。

Core 统一维护文献身份、来源、科学评分及依据、已接受基础解读、附件、解析和科研回执，独立生成完整 `references/review/index.html` 与原详细索引。Learn 读取这些事实，在自身 `guidance/**`、`guidance_reviews/**` 保存教学解释、笔记和进度，不另建可独立改写的文献主库。

独立审阅页采用紧凑七列表格，稳定文献编号不随排序重编，内容与证据默认折叠。主表不再单列“准入与建议”，明确排除的文献及理由集中在底部；暂缓和未判断不等于排除，主表保留也不等于正式准入。原八列表格经显式迁移可保留中文初筛为 `legacy_review_notes`，只作为历史待复核笔记展示，受正文读取权限和完整性检查约束；它不替代当前分析、准入、确认或教学深读。JCR/IF、指标年份/来源与框架期刊评分分别展示，历史派生权重不覆盖当前评分。旧 wheel 不能作为新页面的当前源码验收证明。

AI 先完成逐篇初筛判断、理由与限定用途，人工仅纠正有异议的条目，无需重复判断。缺少判断、缺少依据或依据变化时由 Agent 补齐或复核，而不是要求用户逐篇批准。历史自由文本意见保留，不假定作者就是 AI，也不冒充本轮核验。正式准入和确认状态在折叠详情中保留；底部排除区区分已记录决定与初筛排除建议，当前有效决定优先于旧建议。Agent 通过既有哈希绑定的决定清单提交判断，身份、权限、隔离及科研确认门禁不变。离线重建页面不调用模型，不把高评分自动转换为准入。正文权限不足时隐藏可能引述原文的自由文本理由；既有 `accept`、`exclude`、`defer` 短枚举仅作为元数据保留，不据此提升为正式准入。

### 恢复旧初筛解读

把要恢复的来源放在目标项目内，再明确列出项目相对路径。支持旧初筛 JSON 数组（`key`、`title`、可选 `doi`/`work_id`、`summary`、可选 `admission_reason`）、旧紧凑审阅表，以及使用 `## 编号 | 题名` 和 `- methods：...` 等明确字段的结构化 Markdown。不从自由段落猜测结论，不打开笔记中的附件或链接。单批最多 8 个来源，共读取不超过 8 MiB。

```json
{"purpose":"legacy_review_recovery","sources":["references/review_sources/screening_cards_all.json"]}
```

```powershell
draftpaper prepare-literature-analysis --project <project> --request-file <recovery-request.json>
draftpaper apply-literature-analysis --project <project> --proposal-file <返回路径> --binding-hash <审阅后哈希>
```

应用前检查 `preview` 和 `unresolved`。加 `--work-id` 可只恢复一篇；普通分析及译文仍必须指定 work ID。同一篇的不同来源版本先明确选择，不在一次提议里合并。提议绑定原文件字节、条目或 Markdown 行号、文献、材料版本及旧解读；来源、目标或已接受笔记变化后，重新生成预览。原阅读说明和理由可保留，原始 PDF 摘录、评分和准入决定不从恢复来源导入。

已接受的笔记只供阅读，不是另一份科学主账。无主解读、或主解读可证明是自动摘句时，两种 Core 阅读视图可优先显示恢复的笔记；有作者或已绑定分析时保留当前主解读，后来改稿后也优先显示新内容。权限撤销、身份冲突和已知材料错误仍会隐藏受影响文字。重复应用不生成重复记录，不新建证据绑定、不自动准入、确认、翻译或重算评分。

### 研究分组检索

普通检索的自动规划省略占位刊名和重复请求。中文课题保留题目和实际术语，不用通用英文数据或方法模板填充；回退查询保留课题，不只用学科名扩大范围。这不会改变显式分组检索的查询或原始来源排名。

对于可明确拆解的「面向／针对＋对象＋任务＋的＋方法」题名，默认规划保留完整题名，再增加最多三条短查询。对象、任务和识别出的具体方法记录在 `default_topic_focus`，提供方回执标注这些查询的来源。需要英文查询时，在对象后括注经核对的英文别名，例如「面向滑坡（landslide）提前预警的时序遥感观测」；系统不会自行翻译对象。候选须在论文题名或摘要中命中对象或其别名；只有对象而没有明确任务或方法时继续待核对，不用项目备注补足。其他题名、显式 `--query` 或声明的分组不走这条扩展路线。

未显式传入查询或计划时，`search-literature` 根据当前 idea 和匹配的研究蓝图，分开检索实证与方法背景。新项目没有蓝图时，明确的研究对象与任务也能生成计划。只有实证范围明确时，先执行实证组，不凭空补方法；实证范围不明时暂停默认在线检索，仍可显式导入现有文献。CLI 的 `literature_plan` 报告依据、缺项和具体问题；有文献输出的运行同时将计划记入 `references/query_contract.json`。计划在本地生成，不会绕过 `--no-online` 启动在线发现。

可识别的方法组使用自己的验证设计或应用语境，不必复述实证任务词。实证组仍需满足完整的对象概念和指定的已执行任务证据；方法组也须在摘要或已有方法文本中支持相应用途，不能仅根据题名或未来计划放行。

`literature_plan.status=ready` 只表示计划已生成。`research_scope_screening` 同时展示实证和方法的初筛计数，并区分没有分组候选（`no_scoped_observations`）和没有实证候选通过（`primary_not_screened_in`）。`references/prefetch_relevance_report.json` 给出逐查询原因和锚点缺失计数，编号从 1 起。这些是查询观察，不是独立文献数、身份核验数或正式可引证据。先定位缺口，再细化计划，不把方法补充当成实证。

需要细化或覆盖默认计划时，用 `search-literature --include-online --research-query-plan <项目内相对路径.json>`，不能与 `--query` 同用。只填可公开的检索词；查询文件本身不上传。自动和显式分组使用相同的用途门禁与证据标准。

```json
{
  "queries": [
    {"query_id":"target","group":"empirical","purpose":"primary_evidence","query":"urban heat canopy field temperature","anchors":[["urban","city"],["heat","temperature"],["canopy","tree cover"]],"discovery_anchor_groups":[1,2]},
    {"query_id":"calibration","group":"methods","purpose":"method_background","query":"measurement uncertainty sensor calibration","anchors":[["measurement uncertainty","measurement error"],["calibration","sensor calibration"]]}
  ]
}
```

文件上限 64 KiB，接受 1–12 条不重复查询。每条含 2–6 组概念：同组是备选同义词，须命中全部概念组才满足用途检查。实证还须通过学科及身份核验；方法组须有实际的方法或评价文字，身份核验后也只作背景或方法支持，是可选引用，不得充作本项目数据、结果或结论证据。命中不是科研确认。

若来源元数据容易漏掉某个概念，可选填 `discovery_anchor_groups`：从 `anchors` 中选择至少两组，从 1 编号，不得重复。它只调整 OpenAlex 和英文 arXiv 的结构化检索式。上例先找城市热环境文献，但 Core 仍检查完整锚点，包括树冠概念；排序、用途和身份门禁不放宽。报告保留所选组号和实际检索式；不新增请求，也不改其他来源收到的查询原文。省略时沿用现有查询行为。

```powershell
draftpaper search-literature --project <project> --include-online --research-query-plan qa/research_queries.json --fetch-policy resolve_only --no-code-source-enrichment
```

`resolve_only` 核验身份，不批量获取全文。在 `references/literature_provider_report.json` 查看门禁前候选顺序、分 provider 状态和部分失败。导入种子分开统计；检索命中不等于身份通过、允许引用或阅读完成。不指定查询计划时，不启用这套分组排序。

写书目和重建页面不会从 `pdf_url` 获取 PDF，也不会从裸 `pdf_path` 抽取内容。仍按原规则核验已登记附件及权限。普通检索中身份已核验、用途符合但没有可读材料的候选记为 `review_required`（`readable_material_missing`），不计有效文献。详细索引单列题名和合规 DOI，只用于定位待补材料，不构成阅读证据或引用授权。审阅后通过显式登记、解析或获取补入有权使用的材料。已有可读记录不会仅因这类待补状态被移除。

分组检索在 `queries[].providers[].ranked_work_ids` 保留各来源返回的去重编号，在 `ranked_observations` 保留原始位置和编号（含重复）。合并后的门禁前顺序考虑必要概念、查询里已有的任务词和来源排名。若研究必须有某类观测，把其同义表达作为 `anchors` 的独立一组，只有相同研究对象或场景不算命中这一组。只写在 `query` 中是排序偏好，不是额外的准入门槛或证据评分。候选排序和用途复核对等价的连字符写法使用同一短语规则，不把题名末尾和摘要起首拼成一个匹配。标题通过全部必要概念时，即使没有额外的任务偏好词，也可按原预算进入有限的标题核验队列。一致的观察可补空字段或补全确有相同前文的摘要；数据集和补充材料不能给论文记录提供摘要。标题、作者、年份或 arXiv 明确版本冲突时需要复核，旧 arXiv 版本回执不能核验新版，相关出版 DOI 也不会替换 arXiv 标识。

分组 OpenAlex 路径在[题名与摘要检索](https://help.openalex.org/api/searching/#boolean-search)中按组内同义词 OR、组间概念 AND 组织查询。实证和方法两组的英文 [arXiv 查询](https://info.arxiv.org/help/api/user-manual.html#query_details)也展开已声明的概念同义词。未显式指定发现概念子集时，两个实证路径都加入有限的具体任务词组，不以通用场景词代替任务。合并候选时优先展示摘要有本研究任务依据的实证候选，既往背景和计划不提供这个排序依据。只影响发现和排序，不改用途准入，也不新增请求；普通未分组的 arXiv 查询不变。OpenAlex 方法组可按[引用量检索排序](https://help.openalex.org/api/sorting/)，引用排序不是证据评分。[Europe PMC 覆盖 AGRICOLA](https://dev.europepmc.org/RestfulWebService)，其英文元数据路径也可用于农学主题；元数据缺失或来源不可用如实记入回执。

显式联网的 `method_background` 组还可利用 [DataCite 公开 DOI 元数据](https://support.datacite.org/docs/rest-api)。每个选定发现概念都要有英文表达，Core 用[题名和描述字段](https://support.datacite.org/docs/queries)按相关性取一页，最多十条预印本，保留有效记录原始位置。只把明确标注为摘要的描述当作摘要。DOI 和出处是候选观察，不引入注册版本、引用数量或全文链接，仍需经过同样的用途和身份门禁。普通检索、实证组和离线运行不用该路径。

[OpenAlex 原生作品 ID](https://help.openalex.org/data/#the-openalex-id-scheme) 与落地页是不同字段。没有 DOI 时仍保留合法的来源 ID，已有更强标识时不替换它。新入库的无 DOI 来源可用原生 work key 贯通书目和共享阅读投影。旧 OpenAlex 的标题键记录，只有落地页、题名、完整作者表和年份均一致且唯一对应，才补一条来源回执；写入锁内再次确认归属。旧主键、解读、材料及科学决定原样保留，同一条重复观察不重新取材或核验身份。已补记或暂缓的对应关系记在来源报告的 `openalex_rediscoveries`。来源 ID 本身不能证明跨来源版本关系、材料有效性或科学准入。

分组发现中，两个不同的 OpenAlex 作品 ID 不必单独造成非 arXiv DOI 冲突。两条记录的作品 DOI 和[主载体 DOI](https://help.openalex.org/data/locations/#attributes)必须都相同，主载体均为 `publishedVersion` 且没有矛盾标志；规范化题名、按顺序的作者和出版年也须相同。两条非空摘要相互冲突则仍待审。重复索引在 `source_records` 中标为 `observation_resolution: same_published_doi`，两条来源 ID 和排名均保留。第二条记录只补出处，不带入正文、材料访问权限、引用次数或新身份和材料回执。不同 DOI、预印本和缺少版次证据的情况不适用。

[arXiv 分配的 DOI](https://info.arxiv.org/help/doi.html) 标识作品，不标识某一份已保存的文档版本。对新取得的一对一在线候选，只有原生编号、题名、按顺序的作者姓氏、年份和检索范围相符，才由原生记录代表该作品参加核验。分组检索时，配对 DOI 不重复占组或组内查询的轮次，在独立候选之后按原总预算处理。只有代表记录精确核验通过，才报告 `arxiv_work_alias_deferred`；否则 DOI 仍须单独核验。别名回执不证明自己的身份，也不能用它读取旧全文缓存。明确指定的不同版本、冲突或无法唯一对应的候选、已有已核验回执都不自动合并。缓存回执仅在候选主键和身份输入（含已提供的文档版本）相同时复用。

方法背景（`method_background`）在原角色词不足以说明用途时，也可识别明确的贡献描述。摘要内一句话须既说明作者提出或构建的贡献，又覆盖全部声明概念组；无摘要时才用已有正文节选。不拼接题名或多句文字，不把“拟研究”当作贡献。范围回执以 `anchored_contribution_query_ids` 记录用到此规则的查询，补充元数据后也重新检查。不改变身份、权限、全文要求或实证引用资格。

显式分组联网搜索中，arXiv 元数据请求超时后可按原参数补试一次；全轮合计最多多发两次，沿用串行请求和 [arXiv 请求间隔](https://info.arxiv.org/help/api/tou.html#rate-limits)。成功但为空、授权失败、限流及其他错误不触发补试。只有实际补试的来源行在 `literature_provider_report.json` 中增加按执行顺序排列的 `attempts`。提供方最终状态取最后一次结果；成功结果保留该响应的原始排名。不重跑其他来源或全文流程。

对显式研究分组，身份核验按组、组内查询轮转。先处理过初筛的候选；若一个组完全没有通过项，可先安排至多一条待审候选，其余在预算有余时再轮转。若首位是通过初筛且具有摘要、基本身份信息和本查询来源记录的候选，先让其他来源各有一个符合相同条件的候选参与核验，再轮到同一来源的后续条目。有初筛通过且带摘要的实证候选时，同条查询可随后优先核验一个有稳定标识的待补材料候选。题名须覆盖必要概念；如果查询有额外检索词，题名须包含任务线索，而不只是“田间”“季节”等背景词。查询没有额外词时，题名与全部声明条件一致仍可优先核验身份，但这不自动触发全文获取。原始排名和总名额不变，匹配的缓存回执不占新名额。`paper_identity_resolution_summary.json` 记录预算和缓存命中；超额项仍待核验。

对 `primary_evidence`，只有题名、没有摘要的条目可作为线索，不能通过用途门禁。期刊文章、报告与会议论文一视同仁；精确身份回执并不能补齐材料。用途报告的 `primary_material_pending_query_ids` 列出待补材料的查询，`primary_title_task_query_ids` 仅表示题名线索。只命中主题的待补条目不自动占用按需全文名额；如有明确证据需求，仍可走现有身份、许可和预算规则补材。取得材料后重新核对声明范围，必需的观测、任务或群体应写进 `anchors`，不能只放在用于排序的查询文字里。这一步不等于全文、分析或作者准入已通过。

实证查询可写 `"evidence_anchor_groups": [3]`，要求摘要的方法、结果或可识别的论文自身工作描述中，有第 3 组 `anchors` 的用词依据。组号从 1 开始且不能重复；原 `anchors` 仍全部参与范围检查，每个指定证据组都要有依据，不从自由检索串猜测必需条件。只有背景、否定或未来设想的提及不算依据。未识别的表述留待核对，不自动排除。逐条 `literature_provider_report.json` 记录声明，`research_scope_assessment.primary_evidence_anchor_checks` 区分必需、已支持和缺失组；没找到依据的候选不会仅凭身份核验进入实证池，也不自动占用按需全文名额。明确的证据需求仍走原有权限流程，取材后复查。旧计划可不填，不改上游检索、来源排名或作者确认。

### 来源连接与恢复

可用本地凭据管理器或终端环境提供 `OPENALEX_API_KEY`，不要把值放进查询方案、项目文件、命令参数或报告。Core 只在发给 OpenAlex API 的请求头使用它，重定向不转发。无密钥仍可匿名查询，实际可用性受服务方配额约束。参见 [OpenAlex 官方认证与限额说明](https://help.openalex.org/api/authentication/)。

常规、分组和补查中的通用来源、OpenAlex 与 DataCite 按来源保存本条命令的限流状态。报告区分实际收到的 `rate_limited` 和未发出请求的 `deferred_rate_limit`，其他来源照常查询。Core 不等待或自动重发失败请求：该来源的后续计划查询只有在有效的 `Retry-After` 到期后才继续，无有效时间则暂缓至本条命令结束。OpenAlex 回执中的 `credential_mode` 表示请求配置，不证明密钥有效。`retry_after_seconds` 和 `next_action` 提示何时或如何恢复，不记录密钥、响应正文或错误 URL。有返回候选但 `partial_provider_failure: true` 不是完整检索，重试前可查逐条 `references/literature_provider_report.json` 和 `doctor` 的提醒。主题相关性和身份核验门禁不变。

OpenAlex 静态配置以 `live_availability: not_checked` 明确未查询其实时状态。有效等待值另记录为 `retry_not_before_utc`，到时不代表服务恢复。限量读取错误内容，仅保留能识别的 OpenAlex `rate_limit_reason` 原因代码，不猜未知原因；后续暂缓沿用同一时间与原因，不另发请求。见 [OpenAlex 错误说明](https://help.openalex.org/api/errors/)。

### 冷启动验收

`tools/verify_fresh_literature_workflow.py` 是仓库中的 QA 工具，不是安装后的新 CLI 命令，也不负责生成文献解读。先准备独立的非 editable Core 环境，保留安装所用 wheel 并装好声明依赖；工具核对包与实际文件、依赖健康度、Learn 未安装且不可导入，以及新项目的空文献库。排除名单支持旧短 ID 和新 UUID，仍拒绝已有工作目录或复用项目 ID。不改原研究、不代签科研确认。

使用小型 JSON 输入，且仅含 `idea`、`field`、`query_plan`、`query_plan_sha256`、`forbidden_project_ids` 五个字段。研究问题与学科须可公开；查询文件用输入旁的相对路径，以 SHA-256 固定字节。已知论文种子与评价答案须留在输入之外。

```powershell
python tools/verify_fresh_literature_workflow.py --core-python <独立环境的-python> --research-spec <公开输入.json> --workspace <全新验收目录> --network-mode offline
```

只有显式 `--network-mode online` 才启动主题发现。新目录保留 `environment_and_discovery.json` 和逐命令输出、退出码、时长及自有 PID。已执行命令全为零退出，也可能只是 `partial`：检索质量另行判分；真实解析、六字段分析、译文、双页面、增量恢复和视觉不由该收集器执行或认证。未测得的网络请求数、token 和费用保持未知，不填成零。

### 阅读清单与发布检查

没有登记清单时，普通文献构建是草览。在受治理的输出目录外准备不超过 128 KiB 的 JSON，并使用项目内相对路径传入；每个 Core `work_id` 唯一，`required_material` 为 `abstract` 或 `fulltext`：

```json
{"works":[{"work_id":"doi:10.1000/example","required_material":"abstract"}]}
```

```powershell
draftpaper rebuild-literature-index --project <project> --reading-plan qa/reading_plan.json --record-reading-plan
draftpaper rebuild-literature-index --project <project>
```

第一条命令允许先登记、后补分析。显式提供清单但省略 `--record-reading-plan` 时，必须全部通过才登记，未通过不替换上一版成功输出。Core 把已登记的历史保存在 `references/review/reading_batch.json`，相同范围复用同一版本。增加、移除文献或改变材料要求时，传入新的完整清单和顶层 `reason`；报告会列出上个版本和变化项。不要直接编辑托管清单；已提交的清单缺失或被修改时，须先恢复再重建。

后续普通重建即使不传原始 JSON，也会按已登记范围复核当前材料。Core 核对六个解读字段（问题、数据、方法、发现、局限、项目用途）的两种语言与当前材料绑定。全文要求必须有该篇可核验的解析和可定位段落；只绑摘要、自动摘句、历史笔记或缺译不能通过。两个索引都展示结果。查看 `review_publication.reading`：`reading_coverage_blocked` 表示可以继续补材和解读，但未读完；仅 `reading_plan_complete` 表示本轮全部通过。检查不调用模型、不获取材料，也不确认科研语料。

发布前还会按文献和字段比较上一版与当前已核查的来源。非零退出时查看 `review_publication.issues`；没有依据的缺失不覆盖原成功版。重建成功后，只退役能通过上次提交字节与生成器格式确认归属的过时详细页，不把作者自建页面视作生成产物。若失败前已有权威来源撤权，回滚时隐藏独立页相应正文，并临时暂停托管详细页和文献备注，避免恢复受限内容；文献主账和独立页的其他合法解读仍保留。修复后重建可恢复详细页，已导出的副本不能远程撤回。

切换主解读时，只有上一版展示内容仍与主账中的原字段一致、且该字段自身的绑定确已过期，才能以「依赖变化」解释该字段不再展示。其他摘要过期，不构成无故隐藏此字段的理由。

### 双语补全与 PDF 入口

当前 Agent 在审阅流程中补齐缺失的中文或英文解读，不新增翻译 API，不在浏览器刷新或语言切换时调用模型。译文保存至 `references/review/translations.json`，是显示层派生数据，不是另一份文献库，也不回写科学摘要、评分、准入或确认。每项绑定 `project_id`、`work_id`、字段路径、来源语言、目标语言及原文 SHA-256；原文变化、权限撤销或当前字段不可读时，只隐藏对应旧译文。不能拼接两个含义不同的摘要充当互译，也不能把原文复制到另一语言。

Agent 可调用 `prepare_display_translations(model)` 获取缺项（模块 `literature_review_localization`），填入真实 `text` 后，按 work 提交以下请求；仍沿用现有命令，不新增服务或 Learn 依赖：

```json
{"purpose":"display_translation","entries":[{"work_id":"<Core work ID>","slot":"content.methods","source_language":"en","target_language":"zh-CN","source_sha256":"sha256:<原文 UTF-8 的 SHA-256>","source_text":"<原文>","text":"<真实中文译文>"}]}
```

```powershell
draftpaper prepare-literature-analysis --project <project> --work-id <work-id> --request-file <request.json>
draftpaper apply-literature-analysis --project <project> --proposal-file <返回路径> --binding-hash <返回哈希>
```

prepare/apply 重新核查当前来源并保留作者已有语言内容；提议还绑定修改前的目标译文状态，旧提议不得覆盖较新的译文修正，完全相同的重放可复用。译文缓存是可选显示数据，由文献事务校验和恢复，不列为科研阶段必须产出，也不强行绑定整个文献批次的 snapshot。审阅模型、页面与产物校验清单同步更新，失败时恢复受管理输出。正文原始摘要和历史笔记仍按原文语言标识保留，不冒充本轮解读。没有可翻译材料时保留真实的分析缺口；若尚未补译，原文可在两种界面以明确“原文”标识阅读，不再以“切换另一语言查看”占位。

即使没有阅读清单，已审核的显示译文也在同一事务刷新独立审阅页和详细页。详情只补同一 work、同一字段、同一原文版本的缺失语言；不覆盖作者原文、另一摘要版本或独立的已验证教学内容。

PDF 与论文落地页分别显示。安全在线 PDF URL 不得含凭证或签名参数；本地 PDF 只使用当前已登记、权限允许、精确定位且本次内容核验通过的附件，不扫描相邻目录、不直接信任历史 `pdf_path`。不可用、越界、哈希变化或超预算的附件不生成可点击入口，也不会为了恢复入口自动下载或解析。

显式选定 arXiv 版本时，还要在 PDF 首页的 [arXiv 标记](https://info.arxiv.org/help/arxiv_identifier.html)或独立题头行核对原生编号与版本；文件名、引用列表和外部链接不算版本证明。即使不传 `--work-id`，已登记到特定版本的附件也受此检查。错版或无法证明的附件不外发解析、不发布当前段落或已核验本地链接。原件和历史回执保留；用 Core 复验确切版本，同份 PDF 补齐新回执后可恢复该条目的入口，不必删除旧回执，也不产生科研确认。

正式决定另由只读 `admission_assessment` 投影展示：先核验现有准入 packet/receipt、项目、work 和用途，再核对 receipt 与 active 内容绑定，从原 active 决定读取已接受、排除或暂缓的理由。当前有效决定优先于较早初筛建议；不从 HTML 或导入的同名字段恢复权威。该字段不是第二份主库，不回写 canonical 记录或生成新决定。共享快照保留原文理由，审阅模型按既有语言规则投影；缺译不伪造。正文型理由受所选读取范围、当前权限及完整性规则约束，元数据连接不因此取得正文。v1 schema 仅增加可选字段，旧无该字段的快照仍兼容；完整新安装组合另验。

默认同项目共享。相同 DOI、文件名或字节不足以证明文档版本、权限和证据一致。不同阅读集合与教学排序可以存在，但共同 work 在同输入、同 policy 下的事实必须一致。读取、学习或刷新页面不授予科学确认。

可选 Learn 旧材料迁移现有显式的初筛复核入口，必须先完成材料对账和默认读取切换；复用原验证器，既有证明和用户笔记不改写。所选证明每文件最多 2 MiB，初次材料与证明读取共用指定预算，发布前另作有界复核；这不等于整个 Core 读取链的总字节或 token 预算。命令选定的 Core 客户端贯穿元数据和正文核验，不退回环境默认程序，也不从项目 JSON 选择程序。回执以中英文概括有效、部分可复用和待复核数量，`reviewed` 仅表示报告已生成，不等于全部通过、正式深读或科学确认。当前源码定向验收不替代新私有 wheel、完整联合矩阵及原视觉验收。

使用明确选定的 Core 环境。当前本地候选仍报告 `0.43.2`，不能据此认为公开 `v0.43.2` tag 已包含新接口。核对实际生产方指纹、合同和能力，不自动升级项目 runtime lock。

| 合同/能力 | 标识 |
| --- | --- |
| 共享读取 | `dpl.shared_literature_snapshot.v1` |
| 显式连接 | `dpl.shared_literature_connection.v1` |
| 默认元数据 | `literature.metadata.read.v1` |
| 显式正文 | `literature.evidence.read.v1` |
| 按需结构核验 | `literature.parse_capabilities.read.v1` |

公共 schema 由 Core 提供；Learn 维护消费映射和教学合同，不重复定义同名公共 schema。连接不是访问令牌，每次取证仍核验当前内容、来源和权限。移机后显式重新连接并核对原项目身份。

新项目 ID 独立于题目、学科和目录名；原来已登记的 ID 保持。项目换路径后，重连前核对原项目 ID 与生产方指纹。不得凭同名推断为同一个项目，也不应把已有的两个同 ID 副本当作彼此独立的项目。

本机目录搬迁可用 `reconnect_shared_literature_connection(moved_project, previous_connection=saved_connection)`，其中旧连接须在原位置采集。原父目录仍可核验、原项目目录已不存在且目的地文献提交和 registry 指纹吻合，才返回可用连接；旧目录仍在、无法核验或库已变应先审查，不以首次连接跳过核验。结果仍是只读连接，不证明跨设备已退役其它写入方。

显式 `required_capabilities` 只能收窄旧连接的选择。已通过本机验收的 Learn 适配器在显式连接发现保存位置变化时使用该核验；拒绝时不保存新配置、不退回首次连接。Core 首次连接和共享读取仍独立于 Learn。

## 最小读取

以下为已有 Python API，不是新增 CLI 参数。替换获准项目路径，在选定 Core 环境执行；不获取、解析或修改材料。

```python
from pathlib import Path
from draftpaper_cli.literature_repository import (
    describe_shared_literature_connection,
    read_shared_literature_snapshot,
)

project = Path("/path/to/authorized/project")
connection = describe_shared_literature_connection(project)
if connection["status"] not in {"compatible", "compatible_with_degradation"}:
    raise RuntimeError(connection["reason"])
snapshot = read_shared_literature_snapshot(
    project, scope="candidates", evidence_work_ids=set(), connection=connection,
)
```

空 `evidence_work_ids` 明确只读元数据，不打开 PDF；还须检查 `snapshot["status"]`。损坏、更新中或不兼容不能转换成成功空库。`candidates`、`active`、`confirmed` 范围不同，正式教学保留自己的 confirmed corpus 门禁。

实际取证时重新描述并选择正文能力，再传入非空 `evidence_work_ids={work_id}`。如需结构核验，同时选择 parse 能力并传 `required_parse_capabilities={"text"}`、`{"tables"}` 或 `{"formulas"}`。核验依据实际结构、质量、内容与权限，不凭 MinerU 品牌或“解析成功”判断满足，也不默认读取整库正文。

## 复用与变更

| 状况 | Core 负责 | Learn 负责 |
| --- | --- | --- |
| 已有合格材料和基础字段 | 提供当前合法绑定 | 直接复用，不重复导入或生成同等底稿 |
| 有 PDF、缺所需结构 | 报具体能力缺口并处理解析需求 | 提需求，不另下 PDF 或另建解析主链 |
| 缺附件/需要另一版本 | 统一领取获取或手工补入需求 | 显示共同请求；pending 不当成功 |
| 中断/结果未知 | 原有受控恢复及重试上限 | 不自动重复远端请求，必要时由用户决定风险 |
| 共同基础字段有错 | prepare/apply 核验旧值和证据后接受 | 提议字段修正，不写 registry 或整记录回写 |
| 仅解释、笔记或排序改变 | 科学事实不变 | 只写 Learn 自有内容，不重开科研阶段 |

沿用 Core 既有请求协调、恢复和分析动作，不虚构统一“自动同步”API；目标版本不支持的动作保持待处理，不能直接改 JSON 绕过。保留评分值、状态、policy、provenance 及缺失语义，补来源不清空人工摘要。单篇内容变化只复核实际依赖，其他文献及笔记保留。来源撤回后只有可证明的合法替代绑定才能继续取证。

附件核验默认总预算 64 MiB，显式调整最多 1 GiB；结构核验规范化文件固定上限单文件 8 MiB。超限表示尚未核验，不是损坏，不自动重新下载或解析。

分别记录获取、解析、基础解读、教学四类新增执行次数。新教学目标可以产生 token 消耗；语言切换、搜索、排序和展开不隐式调用模型。静态页面显示自己的输入版本，刷新不是实时同步或作者确认。

## 已知文献的受控获取

`request-literature-fulltext --project <project> --work-id <work-id>` 默认不联网；有效材料可复用，其余返回权限或处理状态。确需获取公开文献时，显式加 `--allow-network --document-class published-public`，单次超时由 `--timeout` 指定（1–600 秒）。当前项目的获取策略仍须允许联网。

未绑定共享连接的 Core 项目也可用 `--work-id doi:<doi>` 申请当前已提交、仅因缺少可读材料而暂缓的在线候选。须有精确发现身份，身份冲突、其它暂缓原因或过期回执都不允许直接获取。相同作品的一致观察保留来源和查询记录，不重复请求或建库。正文须含对应主 DOI，并通过当前相关性门禁；v2 提议绑定发现依据，依据变化后旧提议不能应用。这一步不把待办条目放进共享快照，不放宽原有权限，不授予科研准入。已有本地 PDF 时可走下方的单文件登记。

成功获取不覆盖文献主账，只生成 `references/literature_material_merge_preview.json`（v2）。审阅后使用 `apply-literature-sync --project <project> --packet-hash <reviewed-hash>`，由 Core 重新核对实际材料、原始身份、当前权限、回执及字段差异；旧材料文件和人工内容保留。通用来源合并仍使用独立 v1 预览，旧 Core 不能从旧预览路径误用新材料提议。失败、身份待核查或远端结果未知时不自动重下；过期的未派发请求仅在当前授权下重新领取。

真实私有 Learn 的显式 `request_fulltext` 桥接已在隔离合成项目调用安装版 Core CLI，受控 provider 子进程执行一次，随后两次请求复用同一材料回执；未自动应用提议或改写主账。默认不联网、缺正文能力和迁移未完成的阻断共 5 项定向验收通过。此结果不是实际服务联网质量、旧请求 JSON 全流程、最终双方冻结版本或完整联合 DoD；也不产生准入、确认或发布资格。

## 失败状态与恢复规则

| 观测 | 共享消费者如何处理 |
| --- | --- |
| 文首主 DOI 与 work 冲突，即使另一个 DOI 尚未登记 | 停止绑定；不靠题名相似或显式 work 强绑，不改原评分和证据 |
| 等价 PDF/配置，但消费者的可选 work 参数不同 | 共享一次执行；各自核验期望身份，错误消费者不能使合法缓存失效 |
| 远端发送后超时，本地 pypdf 回退可用 | 保留 `remote_operation_status=outcome_unknown`；上传是否发生无法证明时 `remote_upload=null`，不写 false；本地证据仍须通过质量和权限检查 |
| 再次读取上述回退 | 可复用合法本地结果，但请求仍为未知，不自动重发；显式恢复需接受重复风险，不因此授予联网权限 |
| 来源收集期间配置变化 | 拒绝陈旧发布，保留后来合法提交；用户重试所需来源，不重建文献库 |
| 本地登记来源已有使用限制 | 重复登记不会改变当前权限；收集和批量解析在读取文件前跳过，报告标记 `source_permission_restricted`，不暴露路径。仍合法的来源只有具备经核验的绑定才能支持受管理读取 |
| 已登记附件失联、字节变化或核验超预算 | 沿用 Core 状态。允许阅读的已核验历史解析与当前附件分开标记；变化或未核验的字节不能当作当前证据。已验的 Learn 课程准备在自己的审计中说明原因，不新建获取请求，不改内容未变的历史证据包 |
| fresh/cache 的 JSON 正文包含前导注释后的验证网页 | 返回无效正文及补材料动作，不进入证据；普通内嵌表格与代码示例仍允许 |

远端完成、本地可读、身份、质量和科研确认是不同事实。对未知远端操作，不能以本地回退回执把请求标成远端成功或正式可发布；旧执行者只能写自己的暂存目录，不能覆盖新 owner 的发布结果。

## 联合验收

### 明确选中的本地 PDF

对用户选中的本地或旧材料，使用 `register-local-attachment --project <project> --work-id <work-id> --path <exact.pdf> --expected-content-sha256 <reviewed-sha256>`。仅登记该文件，不扫描同目录其他文献。已有来源可加 `--source-id` 做同内容重定位；默认哈希预算为 64 MiB，可用 `--attachment-read-budget` 显式提高，最多 1 GiB。

确需为已有作品改选新版 PDF 时，传入新文件及其已审阅的哈希，并加 `--previous-content-sha256 <当前选中文档的哈希>`，不要同时传 `--source-id`。这是换版而非移机：保留旧来源和解析回执，拒绝过时或受限的换版请求，不把旧解析用于新版。新版没有已核验解析时，显式运行 `parse-literature-document --project <project> --input <exact.pdf> --work-id <work-id> --parser pypdf --remote-consent deny`。登记不复制、不解析，不代替准入或科研确认。

登记保留主账评分、人工内容及既有来源限制，不复制、不解析、不核验论文科学身份、不接受 runtime 升级，也不授予准入或确认。消费证据时仍核验当前附件是否缺失或变化；文档版本冲突需要显式处理，不能强行当作重定位。旧 Learn 附件、解析和笔记应保留，该 Core 基础入口不等于完整受审阅迁移已经完成。

仅因缺材料而暂缓、身份已精确核验的当前候选，登记后为 `awaiting_document_verification`，不会出现在书目或批量解析任务中。随后通过 `parse-literature-document --project <project> --input <exact.pdf> --work-id <work-id> --parser pypdf --remote-consent deny` 解析经过哈希复核的实际字节。绑定前重查访问权限与发现回执；文首主 DOI 必须匹配，显式 arXiv 版次还须匹配正文版本标记。低质量或无法验证的材料继续待核，已绑定作品保留发现和本地附件两类来历。可读不等于准入、已分析或作者确认；未变且仍获许可的文档复用已有解析。

### 已接受的基础分析

可选私有消费者直接读取 Core 已接受的基础字段、字段状态与实际依赖，不重新生成一份摘要。教学证据包将其标为派生解读，不附加原始证据的 `text` 或 `source_ids`，不能据此获得 `deep_verified` 或科研确认。陈旧、未绑定的旧文字仍保留在 Core，但不作为当前分析输出；选定元数据保留引用定位，不把整份 registry 当作 Agent 原文附件。

显式请求字段时，可从具有当前证据权限的共享快照调用 `describe_basic_analysis_handoff`。Learn 适配器返回同一个 `core_handoff`：当前已接受字段直接复用，缺项交给 Core，未验证的既有字段先复核。`work_key` 只标识项目、作品、摘要组和字段，不是任务领取回执或应用哈希。实际分析仍走既有 Core 依赖核验流程；读取不派发生成。

消费内容指纹排除仅属接受历史的替换哈希，不排除输出哈希与真实输入依赖。单篇复用先核验当前 Core 记录和权限，才允许规范化容器哈希或行地址；源文件、选定元数据和已接受分析仍须一致，原核验文件归档保留。相同分析重复接受、其他记录更新、伪造派生内容及旧包补入当前基础背景均已用真实安装 Core 验证；受影响的映射/课程复用组合 29 项通过。这不是完整教学联合验收，也不是旧材料迁移完成声明。

1. 记录实际 Core/Learn 版本、生产方指纹、项目及能力，不保存凭证。
2. 真实 adapter 首次/再次消费已有材料，核对身份、评分值及状态/出处、基础字段和证据定位；新增等价获取、解析、基础生成均为 0，新增教学单列。
3. 双入口同需求、单篇变化、来源撤回和字段冲突分别测试，比较调用计数、实际写集及受保护笔记。
4. 旧副本先隔离预览再显式归并，原件保留；重复执行不产生第二套主账。
5. 关闭 Learn 后 Core 两页及基础流程完整可用；双语/窄屏视觉和跨平台单独验收。

当前真实 Learn 受控接入已验证元数据、评分值及缺值状态/出处、按需正文、解析请求复用、权限撤回、生产方变化、无关更新及未知请求恢复。私有边界审查发现的重读哈希覆盖和不可用提交仍派发两项问题，已由失败反例复现并修复。正式教学版本现从已有 Core corpus 合同取得，证据包使用 Core 已校验段落及精确位置；两次实际课程准备新增获取/解析均为 0，且仍正确保持教学待核验。新材料请求目标归 Core，旧 Learn 目录不再作为新材料目的地。另一次限定审查发现摘要权限泄漏，先复现失败，再分离无正文身份读取与完整语料正文授权，4 项定向回归通过。五文件 127 项通过属于过程回归；因另一任务同时修改正文筛选链路，不作为双方最终冻结快照的证明。使用实际私有代码和隔离安装 Core，不是 fake consumer。同等基础分析复用全链路、获取 provider 执行交接、私有旧库迁移及合并后安装验收仍待完成，不能扩大成完整联合 DoD。[完整方案与限定证据](superpowers/plans/2026-10-10-literature-review-workbench-and-reference-pipeline-optimization.zh-CN.md)

显式连接只在 Learn 自有 `guidance/core_literature_connection.json` 保存项目/生产方合同；Core Python 由可信宿主选择，不由项目 JSON 选择。已安装 Core 不兼容、生产方或位置变化时要求重新核对连接，不自动修改 runtime lock；没有显式连接时保留既有已验证文件合同。调用连接或读取不会自动确认 corpus。源代码层面的私有适配器不随公共 wheel 发布。
