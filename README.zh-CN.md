<div align="center">

[![AI Research Loop](https://img.shields.io/badge/AI-Research%20Loop-5C4D7D?style=flat-square)](#核心科研能力)
[![Loop Engineering](https://img.shields.io/badge/Loop-Engineering-1D7874?style=flat-square)](#完整科研工作流)
[![Citation Evidence](https://img.shields.io/badge/Citation-Evidence-4C956C?style=flat-square)](#文献引用与独立审稿)
[![Discipline Plugins](https://img.shields.io/badge/Discipline-Plugins-6A994E?style=flat-square)](#学科插件与科研能力扩展)
[![Local First](https://img.shields.io/badge/Local-First-E07A5F?style=flat-square)](#快速开始)
[![Python CLI](https://img.shields.io/badge/Python-CLI-3776AB?style=flat-square&logo=python&logoColor=white)](./pyproject.toml)
[![Source Available](https://img.shields.io/badge/Source-Available-8A5A44?style=flat-square)](#贡献者许可证商业使用和联系方式)

# Draftpaper-loop

**阿里巴巴希望天下没有难做的生意，而 Draftpaper-loop 希望天下没有难写的论文。**

**从研究 idea、学科方法和真实数据出发，生成可审计科研图表、完整论文与可追溯 `main.pdf` 的本地科研工作流。**

[English](./README.md) | [中文](./README.zh-CN.md)

</div>

Draftpaper-loop 把论文写作组织成证据优先的科研 loop：先确认研究问题和可行性，再匹配或补齐数据与方法能力，执行分析并确认图表是否支撑论断，随后基于同一证据版本完成正文、引用核查、学科审查、独立盲评和 PDF 发布。

## 项目定位与当前版本

### 用户可以用它完成什么

- 从研究 idea、已有数据、参考文献或项目代码创建结构化论文项目。
- 生成中英文研究蓝图、claim contract、统计验证要求和主图故事板，并集中交由用户确认。
- 识别单一或交叉学科，匹配 `data_connector`、`method_template` 和 `review_rule`，调用真实项目代码完成数据处理、模型训练、统计分析和科研制图。
- 在能力不足时审计 project-local 代码，并从现有插件、AcademicForge metadata 或公开科研代码仓库形成可追溯的补齐任务。
- 让主图追溯到 research-plan claim、cohort、data plugin、method plugin、run output、evidence ID 和学科审稿规则。
- 按 Results → Introduction → Data → Methods → Discussion 的证据顺序生成正文，并从阶段代码、公式、图表和参考文献重建科学叙事。
- 在正文完成后核查引用支撑、参考文献格式、学科统计标准、结果表述和复现材料，再交给两位独立盲评者。
- 一次补齐作者、单位、ORCID、基金、致谢、数据/代码链接、新文献和定点段落修订，预览候选 PDF 后发布同一 hash 绑定的 `main.pdf`。

**当前版本：v0.43.2。** v0.43 系列整合了文献显式准入、研究合同加固、天文学语义隔离和完整论文生产环境验收。后续框架改进覆盖证据治理与延后对账、整轮核心证据确认、分层 CI，以及文献获取恢复、稳定共享读取和独立双语审阅工作台。更新与验收边界见[最近更新](#最近更新)。

## 核心科研能力

| 科研环节 | 主要能力 | 关键产物 |
|---|---|---|
| 研究设计 | idea 解析、期刊画像、中英文研究蓝图、claim/statistical/figure contracts 和人工确认 | confirmed plan hash、claims、figure storyboard |
| 学科能力 | 单学科/交叉学科识别，数据、方法和审稿插件匹配，project-local 审计和能力补齐 | discipline/capability contracts、plugin bindings |
| 数据与方法 | 数据清单、可行性、阶段归属代码、真实方法运行、公式和变量提取 | data/method manifests、run/formula manifests |
| 图表与证据 | 语义 figure/panel contract、figure-code trace、结果有效性和 Result Support | 主图组、附录图、result manifest、evidence registry |
| 科学写作 | Paper Narrative Engine、章节证据包、Codex 自由写作、Scientific Editor | Results、Introduction、Data、Methods、Discussion |
| 文献与引用 | 学科化多源检索、Zotero、本地 PDF/结构化导入、对称学科门禁、论文身份核验、按需全文、抓取后复核、评分保全、双语 HTML 和引用审计 | identity/fetch receipts、active snapshot、quarantine、`library.bib`、citation evidence、final audit |
| 审稿与发布 | Results 后学科审查、两位独立盲评、作者补全事务、编译和 release hash | reviewer reports、completion packet、`main.pdf` |
| 运行环境与发布 | 只读环境合同、原生 PDF 解析检查、系统 Git 识别，以及隔离的 XeLaTeX/pdfLaTeX/BibTeX 验收 | environment contract、验收回执、双语环境报告 |

<!-- capability:checkpoint_summary_and_runtime_handshake -->
<!-- capability-meta: id=checkpoint_summary_and_runtime_handshake; status=implemented; since=0.35 -->
**确认点透明度与运行时身份。** 每次人工确认前，Draftpaper-loop 都会生成中英文可读决定页、artifact manifest、confirmation request、DecisionBrief、科学指纹、机器审计 JSON 和可读性报告。Agent 会先给出决定页的项目相对路径与本机绝对路径，再说明语义变化、未解决事项和确认含义；技术审计只在显式请求时从 JSON 渲染到缓存。`session-preflight` 会在写入项目之前绑定源码 checkout、wheel、Python、CommandSpec、schema registry、Skill 副本和 plugin catalog。
<!-- /capability:checkpoint_summary_and_runtime_handshake -->

<!-- capability:metadata_first_research_code_sources -->
<!-- capability-meta: id=metadata_first_research_code_sources; status=implemented; since=0.36 -->
**Metadata-first 科研代码来源。** 保留文献可以同步绑定 metadata-only 的 GitHub/Zenodo 代码线索、DOI/版本谱系、provider receipt 和稳定 literature work identity。索引会区分论文来源与代码来源；发现阶段不下载、不安装、不执行代码，也不会把代码线索自动变成正文引用或插件。
<!-- /capability:metadata_first_research_code_sources -->

<!-- capability:safe_research_code_archive_inspection -->
<!-- capability-meta: id=safe_research_code_archive_inspection; status=implemented; since=0.36 -->
**安全归档检查。** 用户单独确认下载后，系统会检查 checksum、路径逃逸、符号链接/设备文件、大小/压缩比、许可证一致性和静态结构，之后才允许进入插件晋升候选。metadata enrichment 和静态检查阶段永不执行第三方代码。
<!-- /capability:safe_research_code_archive_inspection -->

<!-- capability:discipline_aware_literature_identity -->
<!-- capability-meta: id=discipline_aware_literature_identity; status=implemented; since=0.40 -->
**学科感知文献身份闭环。** `search-literature` 默认根据当前 idea 和匹配的研究蓝图，分开检索直接实证与方法背景。范围明确即执行，不增加人工确认；范围不明则指出需要纠正的具体问题，不退回宽泛检索。`resolve_then_fetch_on_demand` 模式下，NASA ADS、OpenAlex 等学科化来源负责发现候选，Core 对 shortlist 生成 hash-bound 身份收据，只有身份明确且确有证据需要时才调用 wheel 内 vendored paper-fetch。抓取后的真实标题、摘要和正文必须再次通过主题、学科和用途门禁；错误、歧义和历史 orphan 不进入活动文献快照。`audit-literature-integrity` 验证 active work 到全文产物的可达性，`quarantine-orphan-literature` 默认只生成预览，必须提供 packet hash 才能 apply，并支持哈希校验回滚。
抓取后复核报告会区分因本轮核验名额用尽而暂缓的候选与其他身份未核验情形。暂缓回执保留候选输入及原因，不附未执行的核验结果。暂缓不等于未找到，也不代表文献可以引用。
检索的紧凑输出保留写入条目数、来源状态、部分失败标记和逐来源报告路径。写入成功不表示检索完整，也不表示文献库有结果。
操作方式见[学科感知文献检索与身份核验](docs/discipline_aware_literature.zh-CN.md)。
<!-- /capability:discipline_aware_literature_identity -->

**文献增量保全与获取恢复。** 在线条目补入同篇本地 PDF 时沿用原 work，增加来源而不清空引用权重、相关性、期刊评分及其策略/出处，也不自动覆盖人工摘要。绑定有效解析后，两种 Core 阅读页使用共同记录，重复同配置解析优先复用经过内容、身份和权限核验的回执；解析不产生科学确认。损坏的文献 JSON 会明确阻止更新，而非被当作空库覆盖；合并预览绑定输入版本，过期预览不能直接应用。全文获取区分权限、限流、网络和无效内容，临时故障最多重试两次并遵守 Retry-After，批量续跑只重试失败文献。验证 HTML 和历史残留文件不算新获取成功；失败回执提供标题、DOI、work ID、合法落地页和本地补材料的下一步，不记录原始凭证或签名下载地址。

**共享材料请求与跨批次复用。** 顺序和批量获取使用同一请求协议，按 work、文档意图和运行时配置复用逐篇回执，不再依赖最近一次全局 manifest 恰好包含该文献。重复请求复用有效结果或共同 pending，批量执行隔离查询文件和输出目录；同篇新版本不误用旧缓存。发布前核验实际文件字节、当前身份及权限，已拒绝的材料保持待核查，不自动重复下载；部分缓存命中不会把其他未完成工作标成整批完成。材料可用与身份核验、准入、科学确认仍是不同状态，真实 Learn 对接另行验收。

已知文献可用 `request-literature-fulltext --project <project> --work-id <work-id>` 复用有效材料或查看权限缺口；新联网获取须明确提供 `--allow-network --document-class published-public`。成功获取只生成独立、哈希绑定的材料提议，随后由 `apply-literature-sync` 复核原始身份、真实正文、当前权限、回执和获准字段。仅替换已审阅材料字段，保留人工摘要、评分和笔记；结果未知时走受控恢复，不自动重试。获取或绑定都不等于科研确认。

当前 Core 也可对详细索引中「**身份已核验，仍缺可读材料**」的在线候选发起请求：若精确 DOI 仍与当前发现回执一致，使用 `--work-id doi:<doi>`。同一 DOI 的一致观察共用一次请求，有冲突则继续待核。正文自身须能证实该 DOI，并通过当前相关性复核；审阅并应用材料提议之前，候选不进入书目。入库不等于已分析或正式准入。`resolve_only` 项目策略仍禁止新联网获取。

已有合法本地 PDF 时，[精确登记](docs/shared_literature_contract.zh-CN.md#明确选中的本地-pdf)可用同一作品 ID 和已审阅 SHA-256 先暂存映射，再对同一文件运行 `parse-literature-document --parser pypdf --remote-consent deny`。暂存不会入书目或进入批量解析；文档身份、可验证版次、文字质量、相关性和权限都通过后，才形成可读记录。全程无需联网。

共享证据读取区分资源预算与内容完整性：段落文件超限会提示本次尚未核验，而不是误报证据损坏或要求重新下载。未核验内容不进入证据消费，原记录和材料仍保留。

等待用户或结果未知的材料请求可以通过 `recover-literature-request` 先预览、再按哈希授权一次重试。恢复本身不联网、不解析、不授予权限；结果未知时须明确承认重复调用风险。随后原命令重新核验材料与权限，优先复用有效回执，并保留领取次数上限和可重放恢复记录。

如果完整材料及回执已经落盘，只是进程中断导致请求状态未登记完成，原命令会在显式恢复后核验并复用该请求的唯一有效回执，不增加 provider 调用或领取次数。只检查所选请求的有限暂存记录，不扫描全文库；存在多个候选、路径不安全或权限已撤回时停止并提供人工处理指引，不自动挑选或重新下载。该恢复只补材料状态，不等于文献身份复核、科研准入或作者确认。

**解析身份与证据版本。** 文档身份核验使用文首材料，不以参考列表中的 DOI 绑定本篇论文；主 DOI 冲突优先于题名相似，即使冲突 DOI 尚未登记也不能强绑。`retain_only` 跳过正文解析和外发；不同解析器版本/配置分开保存，缓存须通过内容与身份校验，低质量提取不会自动进入可用证据。等价解析按内容和实质配置共同领取，是否传入可选 work ID 不制造重复执行；每个消费者仍核验自己的期望身份，错误请求不破坏合法缓存。原始输出按执行者隔离，旧 owner 不能覆盖恢复后的结果。解析完成仍不等于基础分析、深读或科学确认完成。

远端超时后 pypdf 回退成功时，分别显示“本地文本可用”和“远端结果未知”；不能据回退推断未外发或远端已完成。再次请求可复用合法本地回退，但不自动重发远端请求；恢复仍需明确接受重复调用风险。正文验证覆盖 fresh/cache 及 JSON 中前导注释后的完整 HTML/验证挑战，同时保留正常 Markdown 内嵌表格和代码示例。

**文献事务与稳定共享读取。** 合并、索引重建和解析绑定在同项目内串行提交，保留可恢复回执；失败恢复受管理文献产物及联动的项目/阶段状态，不复制或删除整个 PDF 库。兼容投影与权威 registry 冲突、未知 schema 或记录身份/数量/哈希不一致时拒绝静默覆盖；同一解析键不能绑定不同内容。只读共享入口校验完整提交及产物哈希，更新未完成或文件被改动时明确报错，不把损坏状态变成空库。明确文件列表的状态事务不再遍历论文数据目录；普通阶段推进不改变文献内容指纹。该入口提供 Core 事实读取边界，不代表 Learn 实际对接已经完成。

旧 registry 与兼容记录完全一致且完整性有效时，读取直接保留原记录，不因新版归一化增加出处字段而误报冲突，也不在读取时补造历史 provenance。真实字段差异、未知合同和损坏哈希仍须显式处理。

来源收集在项目锁外读取，发布时核对来源配置并通过同一短事务提交；成功收集不会破坏既有共享提交。收集期间配置变化会拒绝陈旧发布，不覆盖后来的合法更新；收集报告本身不授予文献准入或正文核验。

**独立 CLI，可选 Learn 接入。** Draftpaper-loop 不依赖 Learn 的私有包、服务、许可证或目录；未安装或关闭 Learn 时，Core 自身的文献获取、导入、解析、评分、基础分析、两类阅读页和科研工作流仍可独立使用，各功能原有依赖、授权和证据门禁保持不变。可选 Learn adapter 消费 Core 公共合同，不反向成为 Core 的运行依赖；两者分别验收，Learn 联合验收未完成不单独阻塞符合自身条件的 Core 发布。

[Core/Learn 共享文献接入手册](docs/shared_literature_contract.zh-CN.md)提供已有读取 API、显式能力选择、所有权、复用规则及真实 adapter 待验清单。候选接口按实际生产方指纹识别，不能只凭安装包版本判断已经支持。

可选私有消费者的旧材料迁移采用“预览、材料对账、显式切换读取”的流程。独立操作入口要求明确指定 Core 环境并授权证据读取，解析另行显式开启；正常 Core 提交更新后可以续跑，运行时、项目、能力和逐篇证据变化仍须核验。迁移复用当前已核验的登记，保留原附件和笔记；结果未知时先核对已提交事实，不自动重复登记。默认读取切换不覆盖其他已有连接；发布回执前连接被作者改写时转为待复核，不误报成功，也不提升科研或教学状态。该私有实现不包含在 Core wheel 中。共享对接按实际版本组合单独验收，不能用 Core 独立验收代替旧解读依赖迁移、完整私有运行时或跨平台联合验收。

实际 Learn adapter 的隔离验收中，重复应用同一已审阅的迁移只保留一条材料登记和一次显式解析。切换默认读取到 Core 不改原笔记，重复激活也不改写 Core 文件。

**Learn 的显式共享接入。** 本地受控对接已验证：Learn 从明确选定的 Core 环境读取同一 work、评分数值及缺值状态/依据，并按需读取经过 Core 核验的正文；解析需求交回 Core，沿用同一请求和回执，不复制 PDF 或直接修改文献主库。连接只保存合同与生产方元数据，项目文件不能选择待执行程序；权限撤回、生产方变化和未知请求仍受 Core 检查。完整教学、私有旧库迁移、视觉与跨平台另行验收；这些本地候选验证不等于公开 v0.43.2 已包含新接口。

**正式教学输入与材料复用。** Learn 可从 Core 已确认语料合同绑定权威版本，而非从缺失字段猜造 hash。元数据连接只取得无正文的版本身份；完整语料中的摘要另经当前正文权限核验。教学证据包复用 Core 已校验的选定段落并保留精确位置，不把片段当完整全文，不重复解析或复制 PDF。新材料需求统一交给 Core，旧 Learn 材料只作为兼容读取输入；读取和准备教学不等于教学已核验。双方合并后的最终回归、获取 provider 执行交接及旧库迁移仍单独验收。

**独立文献审阅工作台。** 文献输出和 `rebuild-literature-index` 同时生成 `references/review/index.html` 与原详细索引，不依赖 Learn 或正式语料确认。审阅页保留紧凑七列表格：稳定文献编号、阅读顺序、题名、引用角色、评分和期刊信息并列，数据/方法/结论与证据默认折叠，支持中英文切换和来源筛选；明确不准入的文献与理由集中在底部。在工作台、详细索引和单篇之间打开库内链接时，即使浏览器禁用本地存储，也保留当前语言。当前 Agent 显式补齐并保存缺失译文，按原文字段哈希局部失效，不调用额外翻译 API，也不在页面刷新时调用模型或重开科研确认。原始摘要、历史笔记不冒充当前双语解读。已核验本地 PDF、安全在线 PDF 与论文落地页分别提供入口。JCR/IF 与框架期刊评分分别展示，缺值、来源和未知年份不伪造。旧八列表格可显式迁移为待复核历史笔记，不覆盖当前分析或提升准入/确认。单篇详情用默认折叠的「历史解读」保留旧内容，不重复显示当前已有的解读。纯重建不联网或解析，手工页不静默覆盖，受限材料不进入正文区。基础审阅、科学确认与 Learn 深读分别记录，完整联合及视觉验收另行完成。

准入初筛由 AI 先判断并记录理由及限定用途，人工仅纠正异议。已核验准入见逐篇阅读状态，明确不准入的理由集中在表下，不单设「准入与建议」列。缺项或依据变化由 Agent 补齐或复核，确认和深读仍分开。历史意见不冒充本轮 AI 核验，正文理由受当前读取权限约束，高评分不自动转为准入。

**显式 Core 连接。** 只读 API `describe_shared_literature_connection` 提供选定项目、实际代码指纹、共享合同及可用能力；默认只选择元数据，读取证据须显式选择对应能力，且仍检查当前 work/来源权限。共享读取传入 `connection=` 后核对运行时与项目，移机须显式刷新连接，不要求重新导入文献库。独立创建的项目即使同题同名也有不同 ID；已有 ID 和目录命名规则不变。本机显式重连接口还核对原位置是否仍存在、搬迁前后的文献提交是否一致。通过本地配对验收的 Learn 适配器在显式重连发现保存位置变化时调用该检查，不扩大权限。连接描述不更新 runtime lock、不授予 Core 写权限。仅显式发现或绑定连接的读取核验框架源码，普通状态查询与页面生成不新增该扫描。

共享读取复用已有基础解读与合法解析证据，不重复获取、解析或生成等价摘要。显式重绑后，审阅工作台优先采用当前字段核验结果，不再被解析时留下的粗粒度过期标记误导；真正过期的字段仍需复核。内容可读不等于科学确认或教学完成，真实 Learn 消费仍需单独验收。

**按需解析能力核验。** 共享读取 API 可对明确选中的文献指定 `required_parse_capabilities`（`text`、`tables`、`formulas`）；绑定连接时须选择 `literature.parse_capabilities.read.v1` 能力。核验依据实际规范化块/标记、内容字节和当前权限，不凭 MinerU 名称或用途声明推断表格、公式可用。缺结构只提示该篇需补解析，不自动下载或重解析；普通读取不增加能力扫描。显式能力核验的规范化文件上限为单文件 8 MiB，超限表示本次未核验而非损坏，附件预算不能提高该上限。能力复用还须有 `parsed`/`fallback` 终态及合格实际结构；失败、处理中或未知回执不能凭文件完整就变成可用证据。旧空解析字段继续兼容，缺状态的旧回执不能据此升级能力；异常以中英文给出核查/恢复指引，不自动重试或重下。结构存在不代表完整覆盖、科学正确或作者确认；实际 Learn 消费仍需单独验收。

**引用次数与评分依据。** Zotero 和在线检索未提供引用次数时保留未知，不再填成 `0`；明确的零值仍保留，非法计数不会中断整批归一化。同一文献补来源时，缺失计数不覆盖已有有效值。引用次数与提供方、获取时间一起保留；不同平台的观测分别记录，不自动取最大值，历史时间未知时不补造。两个双语阅读页可查看当前计数的来源和时间。新计算采用版本化 `dpl.reference_ranking.v2` 策略；缺少引用次数时不伪造引用影响力分量，综合分仅使用可用依据并标注“部分依据 / Partial inputs”。计算输入、缺失项及公式可核查；不会批量改写历史零值或把既有人工评分自动升级。

共享阅读的准入状态核验同项目的 packet、回执、唯一 work 和科研角色；单独存在的活动清单或导入的 `admission_state` 不算已核验准入。确认状态读取当前有效的 Core 语料确认合同，页面以中英文分别说明“已准入”“已确认”和“深读尚未核验”，不把这些状态藏在技术哈希中。普通派生页面重建不因此使有效准入失效；身份或科研用途变化则需复核，原记录和笔记保留。实际 Learn 深读状态接入仍需单独验收。

新的准入回执还绑定活动清单内容，修改准入理由或门禁覆盖决定不能沿用旧回执；当前候选的科学门禁变化也需复核。旧回执缺少内容绑定时不自动补造哈希：已有同项目、仍有效的明确 Core 确认可经核验继续读取，否则重新审阅准入包。此过程不改写旧回执或自动确认论文项目。

无 DOI 文献的准入同样采用 Core work 身份，不因旧索引的标题别名被误挡。解析绑定记录来源与相同内容的对应关系：撤回一个来源后，仅在另一登记来源仍合法且内容与解析字节均通过核验时保留该解析片段。来源不明的旧摘要仍待重新绑定，work 级限制不能绕过；新增同内容来源可通过 Core 显式补绑定复用已有解析，不重建第二套文献库。这不代表所有教学分析的逐字段恢复或真实 Learn 对接已经完成。

**基础分析逐字段绑定与局部复核。** 新生成的基础概括记录实际使用的题名、摘要或全文片段；显式分析还可绑定已核验解析、段落及文献集合。输入或输出变化只隐藏受影响的旧分析字段，其他有效字段和原记录保留，不因新增另一篇文献就全部重读。旧人工摘要不会自动升级为已核验。修正采用先准备、后按已审阅 hash 应用的流程；期间输入或目标字段被作者修改会拒绝旧提议，不覆盖无关评分、来源或笔记。绑定有效不等于科学正确、作者确认或完成教学深读；真实 Learn 分析接入另验。

共享读取支持按 work 选择证据。准备单篇分析提议时保留完整集合元数据，但只核验目标文献及实际绑定依赖，不读取无关文献的解析正文；未请求的正文明确标为未读取，不冒充已核验。正常索引重建仍按自身范围生成完整页面，不能以单篇选择绕过来源权限或科学门禁。

目标文献变为仅元数据或禁止正文消费时，旧分析提议同样会被拒绝，即使题名没有变化。正文未被请求读取，也不能据此给分析标记当前有效。

**本地附件变化核验。** 受管理读取核验本地文件夹或明确映射的 Zotero 来源中的精确 PDF，不递归扫描 Zotero 库来猜测附件；即使文件大小和时间戳未变，内容替换也会阻止旧解析作为当前证据。仅时间戳变化不重解析；附件失联保留可核验的历史解析并明确说明，新版附件不能混用旧回执。纯元数据请求不打开 PDF。单次附件核验默认总预算 64 MiB，分析 prepare/apply 和 `rebuild-literature-index` 可用 `--attachment-read-budget` 显式调整字节数（最多 1 GiB）。两类 Core 阅读页共享一次核验；预算不足时保留允许阅读的已存解读，标为**核验暂缓**，而非未分析或文件损坏。展示内容不向严格证据消费者提供未核验的证据、本地 PDF 链接或分析绑定。已知权限、身份和材料错误仍会限制受影响内容，不触发下载、解析或科学确认。

Core 将 `bibtexparser` 限制在已支持的 1.x API（`>=1.4,<2`），避免全新安装误选不兼容的 2.x 后首次建库失败；不要求安装 Learn、自建 MinerU 或 GPU 环境。
解析质量检查同时识别单数和常见复数 `Methods` / `Results` 标题；质量策略版本进入解析请求与缓存绑定，避免静默复用旧的误判结果。策略变化本身不启动解析，也不晋升科研证据。

**状态查询与正式核验分离。** `status` 不遍历文献正文、解析缓存和附件目录，也不为查看进度运行完整治理审计；它仍检查方法代码、文献主记录等工作区变化，并明确返回核验范围不完整、无发布资格。正文未被检查不等于正文未变化。需要完整证据检查时运行 `audit-evidence-governance --purpose audit`；显式漂移、对账和发布门禁仍默认核验完整材料，不以轻量状态结果放行。

**可控旧库迁移与证据复核。** 迁移 v2 先绑定输入并生成预览，应用必须提供已审阅的 packet hash；手工审阅页先逐文件归档再替换，回滚只恢复受管理文件，保留新增 PDF 和用户笔记。准入时重新检查原输入，来源、用途、确认和教学 manifest 更新纳入完整提交。共享 active 集合来自显式准入，不来自搜索候选；读取解析证据时检查独立的文件字节哈希，旧回执需补验证。受限来源的旧分析缺少逐来源绑定时，保守只显示元数据并请求重新绑定，不删除原记录。

重复应用同一份已完成的迁移时，Core 先核验完整提交、归档原件和当前产物，再复用原回执，不重新建库、生成页面或获取材料；原附件、人工摘要和 Learn 笔记保留。产物后来被改动、归档损坏或提交尚未完成时会阻止复用，要求恢复或重新审阅，不能以旧回执覆盖新内容。

可选 Learn 消费端在显式完成材料迁移和读取切换后，可复核原有初筛证明，只复用仍符合当前证据的字段；缺证明或证明被改动时保留历史并报告待复核，不重新生成解读或提升科研确认。证明按所选文献有界读取，复核始终沿用命令明确指定的 Core 环境；这不是 Core 的运行依赖，也不代表完整联合迁移已放行。

**证据身份与可读阶段审查。** 当前框架会在 Result Support 或 checkpoint 审查前验证 `MetricEvidence`、`CountEvidence`、`AggregationContract`、`PrimaryMetricContract`、`RunEvidenceBundle` 和 `FigureCodeTrace v2`。`dpl.checkpoint_summary.v6` 将作者可读的 `HumanDecisionBrief` 与 JSON-first 完整审计分离，记录 scientific/audit/presentation 三类指纹，将 StageActivity 限定在当前 checkpoint window，并把主图与决定陈述绑定。系统先核对身份再比较数值；不同 cohort、run、模型、验证设计或分母会被标记为不可直接比较，不会被静默合并。 确认页直接用文字说明哪个事实或图表发生了变化、原值与新值或科学含义是什么，以及去哪里核查当前证据。缺少上一版图像时会明确提示；哈希仍保留在技术审计中。

**证据治理与延后对账。** 修订周期现在把可信科学基线、实时工作区和每一代候选版本分开保存。`author_edit` 允许作者先连续修改正文、图表、代码和方法，再统一进行一次证据对账；`live` 模式则保留即时的上游路由。系统会发现声明科研目录中的编辑器直接修改，同时把生成回执和缓存排除在科研漂移集合之外。绑定 packet 会通过 JSON Pointer 或可审计的 CSV/TSV 唯一键行选择器读取真实来源值；只读命令 `audit-evidence-governance` 可生成结构化治理报告和可选的中英文 HTML。LaTeX/PDF 预览会明确标记为未对账草稿，不能直接成为发布版本。严格晋升要求候选哈希、父基线与不可变的 C3 用户确认回执精确匹配；科研语义变化必须先经过同一候选的用户确认，再完成对账。基线损坏、覆盖不完整、绑定过期或缺少治理自检时会阻止发布，但不会删除作者草稿。

**核心证据整轮确认。** 每轮 C3 可把已知的结果、图表、绑定和论断工作登记为一个可恢复批次。就绪检查会列出未完成或范围未分类的任务，并在请求确认前生成中英文预览；只有全部核验通过并冻结的候选才能建立 C3 决定页，重复发布同一候选会复用原请求。作者阅读的确认页会用自然语言概括本阶段实际记录的工作，列出已完成任务及其证据和产物链接，并说明确认后的下一步和必须保持不变的科研事实；缺少阶段概述或后续科研边界时，可读性门禁会阻止批次确认页通过。完整技术审计另行保留。未知任务范围会阻断发布，且批次准备不能把已登记的核心证据任务移出 C3 范围。若完整科学身份证明后续刷新只改变了审计或呈现内容，`continue` 会通过连续性回执沿用此前的用户决定。旧版 v1 修订周期必须依据精确的源记录哈希和显式任务清单迁移。旧版 v2 包只有在包内容、任务范围和冻结候选均有效且完全匹配时，才可追加封存关联，不改写 checkpoint。仍待确认的请求仍须作者确认；已有有效用户批准仅能恢复消费同一 checkpoint 的同一候选。拒绝、要求返修、Agent 或 system 回执都不能复用。范围不完整或候选不匹配的旧请求仅保留为审计记录，任何决定都不会转移到新候选。

### 从早期版本到当前框架

- **v0.1-v0.13：论文项目与科研阶段地基。** 建立参考文献、期刊画像、research plan、方法/结果/讨论写作、artifact 追踪、Zotero、数据观察、科研绘图和阶段归属代码。
- **v0.14-v0.20：学科插件与结果支撑链。** 引入数据连接器、方法模板、review rules、插件充分性、AcademicForge/GitHub 候选补齐、跨学科执行账本和 Results 后学科审查。
- **v0.21-v0.28：科学叙事与证据语义。** 引入 Paper Narrative Engine、章节证据包、自由写作与 Scientific Editor、run/cohort/estimand 绑定、语义图表合同、独立盲审和可复现审稿包。
- **v0.28.1-v0.33：事务、发布与精确恢复。** 完成 artifact DAG、统一 CommandSpec、科学非零退出状态、作者补全事务、稳定段落定位、跨期刊/跨平台 wheel 回归、Result Support v3 和 release hash 绑定。
- **v0.34-v0.35：全学科文献质量与文档证据。** Query Contract v2 保留多语言主题锚点，provider 按学科和语言规划，相关性与角色覆盖由内容证据决定，本地 PDF 规范化为绑定 work identity 的 evidence passage。pypdf 是默认路径；官方 MinerU Agent 只在授权且满足质量条件时升级；自建 CPU/GPU MinerU 只通过通用 endpoint 合同和部署建议支持。
- **v0.36-v0.37：代码来源、阶段透明度与发布质量闭环。** 保留文献时同步发现 GitHub/Zenodo metadata-only 代码来源，保留 version DOI、paper-era lineage、许可证和 provider receipt；人工确认前生成中文阶段成果包并返回双重路径；runtime preflight、语义漂移治理、归档安全审查、Ruff no-new-debt、源码/wheel/Skill/schema parity 和 Definition of Done 审计共同保护发布一致性。stars/forks 和论文/软件引用量用于候选排序与解释，不能替代科研验证。
- **v0.37.1-v0.40：委托审查、纵向一致性与文献身份闭环。** 分级 Agent delegation、StageActivityBundle、不可变科学基线和 canonical facts 保护多轮执行；Query Contract v3、对称学科冲突、默认身份解析、按需全文、抓取后复核、active snapshot 可达性和可回滚 quarantine 共同阻止跨学科误召回及历史 orphan 重新进入写作上下文。
- **v0.41：可读科学确认与语义连续性。** v5 checkpoint 让决定页可读而不丢失技术审计；科学、审计与呈现身份分离。派生产物或呈现重建会沿用有效用户确认；指标、cohort、split、方法、图表语义或论断边界变化会用明确的语义差异重新打开 C3。
- **v0.42-v0.43 与后续 main 更新：审阅、部署与迭代证据治理。** 统一审阅包、文献准入、完整论文生产环境和学科隔离合同，进一步衔接“先改后审”、事实/图表可读变化、插件重跑恢复与分层 CI。v0.43.2 之后的改动在下方单列，待正式打标签后再归入新版本。

版本号用于解释能力来源；日常使用由当前研究问题和项目状态驱动，`status`、`doctor` 和 `run-pipeline` 会给出下一步。

## 快速开始

### 0. 验收完整的论文生产环境

Python extras 只安装 Draftpaper 的 Python 能力，不会安装 TeX 发行版、Visual C++ 运行库或系统 Git。Windows 请按[环境部署手册](docs/environment_deployment.zh-CN.md)采用 MiKTeX 25.12 私有安装路线，然后执行：

```powershell
.\tools\bootstrap_windows_environment.ps1 -Mode Check
.\.venv\Scripts\python -m draftpaper_cli doctor --target publication --json
.\.venv\Scripts\python -m draftpaper_cli verify-environment --target publication --compile-latex --output .tmp\environment-verification
```

验收命令只会把 JSON 回执、双语报告、PDF 和日志写入指定输出目录。不要在真实论文项目内运行；端到端验收还需要在独立的 Draftpaper 临时项目中编译一次。

### 1. 安装真实论文常用的绘图档位

PowerShell：

```powershell
git clone https://github.com/xiejhhhhhh/Draftpaper_loop.git
cd Draftpaper_loop
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -U pip
.\.venv\Scripts\python -m pip install -c requirements\runtime-constraints.txt -e ".[plotting]"
.\.venv\Scripts\draftpaper doctor --json
```

bash/macOS/Linux：

```bash
git clone https://github.com/xiejhhhhhh/Draftpaper_loop.git
cd Draftpaper_loop
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -c requirements/runtime-constraints.txt -e ".[plotting]"
draftpaper doctor --json
```

### 2. 让 Codex 驱动工作流

在 Codex 中打开仓库目录，并说明 idea、数据位置、目标期刊和已有代码：

```text
使用当前仓库中的 Draftpaper-loop 为这个 idea 创建论文项目。
先读取 idea、数据和已有代码，识别学科与能力缺口，生成中文版研究蓝图给我确认；
确认后按项目状态执行数据、方法、图表、论文写作、引用核查、两位独立盲评和 PDF 编译。
```

Codex 负责科研推理和自然行文；阶段状态、证据绑定、写入范围与人工确认由 Draftpaper-loop CLI 合同记录。

### 3. 最短 CLI 路径

```powershell
draftpaper create-project --idea "Your research idea" --field "astronomy machine learning" --target-journal MNRAS
draftpaper status --project .\projects\<project>
draftpaper run-pipeline --project .\projects\<project>
```

`run-pipeline` 会在研究蓝图、结果支撑路线和最终发布检查点停下并推荐下一条命令。论文项目默认位于 `projects/<project>/`，成稿位于 `projects/<project>/latex/main.pdf`。

基础教学视频：[Bilibili](https://www.bilibili.com/video/BV1LKjS6gEh4/)

## 完整科研工作流

```text
idea、已有数据、项目代码与文献
  -> 创建独立论文项目
  -> 识别学科与目标期刊
  -> 检索/导入文献并建立引用证据
  -> 生成中英文研究蓝图、claims、统计合同和主图故事板
  -> 用户集中确认研究蓝图
  -> 评估插件充分性并审计 project-local 能力
  -> 执行数据插件、方法插件和真实项目代码
  -> 生成主图组、支撑图、结果表与证据注册表
  -> 验证结果是否支撑研究论断
  -> 接受证据、收窄论断或补充数据/方法
  -> Results -> Introduction -> Data -> Methods -> Discussion
  -> Results 后复合学科 review-rule 审查与语义修复
  -> 最终作者补全和定点修订
  -> 最终 citation audit
  -> 两位独立盲评者
  -> 完整性、期刊格式和 PDF 编译验证
  -> 确认 release hash
  -> latex/main.pdf
```

### Loop 和人工控制

```text
读取项目状态
  -> 选择当前阶段动作
  -> 执行并生成结构化产物
  -> 验证科学合同和文件 hash
  -> 记录 artifact、run、evidence 和人工决策
  -> 输入变化时精确标记下游 stale
  -> 诊断失败并回到对应阶段
  -> 重复直到成稿可发布
```

确定性合同负责项目状态、cohort/run 身份、插件来源、图表语义、公式、引用、stale 传播、写集和 release hash。Codex 或其他 Agent 负责开放性的文献理解、方法设计、科研推理和自然写作。

三个集中人工确认点是：

1. **研究蓝图确认**：一起查看研究问题、claims、cohort、数据/方法需求、统计标准、主图组和可行性边界。
2. **关键结果与论断支撑确认**：一起查看真实运行、核心图表、指标、不确定性和最大可支持论断，并决定后续路线。
3. **最终稿与发布确认**：一起查看作者补全 packet、候选 PDF、最终引用审计、两位盲评意见和 release hash。

在展示上述任一确认点之前，Draftpaper-loop 会先在
`review/checkpoints/<checkpoint_id>/` 写出一个离线成果包。用户应先打开中英文
`stage_summary` 决定页：它展示科学问题、相对上次的语义变化、主事实与主图、论断边界、
排除范围和重新确认条件；完整技术审计保留为 `stage_audit.json`，仅在需要时按需渲染。
研究蓝图另使用版本化 `HumanReviewPacket`，且必须等本轮待办完成后才请求确认。Agent 会先给出
决定页的项目相对路径和本机绝对路径，再说明差异、阻断项和确认含义。决定是否需要新的 C3
由 `scientific_decision_sha256` 而非不断变化的审计包 hash 决定；科学内容未变时会使用
continuity receipt。详见[人工确认点成果包](docs/human_checkpoints.zh-CN.md)。

### 结果支撑不足时的两条路线

<!-- capability:result_support_two_routes -->
<!-- capability-meta: id=result_support_two_routes; status=implemented; since=0.18 -->
- **论断收窄路线**：冻结已确认图表和指标，下调 claim 强度并重新生成受影响正文。
- **数据/方法补强路线**：补充数据角色、清洗、方法实现或验证，随后重跑相应的证据、图表和正文链。
当前按整份 result-support checkpoint 选择一条路线，多 claim 独立分治列为后续能力。
<!-- /capability:result_support_two_routes -->

<!-- capability:result_support_checkpoint_v3 -->
<!-- capability-meta: id=result_support_checkpoint_v3; status=implemented; since=0.32 -->
Result Support v3 优先读取当前 resolved evidence，其次读取 selected run manifest 和明确 run-bound 的结果表。路线绑定当前 checkpoint hash；Results 后发现的 cohort、指标或图表证据问题会回流到同一个 checkpoint，保持正文与证据版本一致。
<!-- /capability:result_support_checkpoint_v3 -->

## 学科插件与科研能力扩展

**插件失败后的恢复。** 同一需求、同一插件的更晚有效项目执行可以解除旧执行失败；不同绑定的成功、fixture 或缺少合格输出证据的事件不能解除，之后的新失败仍会阻塞。执行账本保留完整历史，当前产物有效性另由证据与漂移检查验证。

### 数据、方法和审稿规则

`draftpaper_cli/discipline_modules/<discipline>/` 注册三类正式科研插件：

- **`data_connectors`**：数据访问、读取、解析、清洗、标准化、cohort 构建和质量检查。
- **`method_templates`**：统计分析、特征工程、模型训练、验证、消融、不确定性估计和科研制图。
- **`review_rules`**：按学科和方法核验统计标准、baseline、split/leakage、拟合或分类质量、校准、稳健性、图表-论断一致性与复现要求。

插件 manifest 声明运行等级、验证等级、依赖、输入输出、fixture 和 provenance。合同、mock 和 fixture 用于验证接口；主图证据要求经过真实项目或 live 运行验证的输出及 hash。

research plan 生成 discipline/capability contracts，将每个 claim 和 figure requirement 分配给主学科、次学科及相应 data/method/review 能力。能力缺口按以下顺序补齐：

1. 审计项目现有数据/方法代码和运行产物，形成受限 `project_local` binding。
2. 搜索当前 registry 中可复用的插件。
3. 从 AcademicForge 等 registry metadata 提取候选能力。
4. 审计公开科研代码仓库的许可证、结构、复现性和输入输出。
5. 由 Codex 生成项目专属实现并在当前项目验证。
6. 通用能力另行经过 generalize、fixture、overlap、license 和人工确认后 promote。

数据与方法补齐路线都有可审计结果、且关键输入或实现仍缺失时，图表阶段才形成明确阻塞诊断。

### 主图可追溯链

```text
research-plan claim
  -> data requirement -> data plugin/project-local binding
  -> method requirement -> method plugin/project-local binding
  -> verified run output
  -> evidence ID and cohort view
  -> figure/panel contract
  -> Results claim
  -> applicable discipline review rules
```

数据和方法插件生成真实图表输入与方法输出；匹配的 `review_rule` 在 `review-results-with-discipline-rules` 阶段核验图表和 Results 表述。

### 外部能力如何进入插件体系

公开科研代码和 AcademicForge 采用 metadata-first 的候选流程，保留 repository、commit、license、依赖、输入输出、运行等级和来源记录。候选通过 `generalize-plugin-candidate`、`validate-plugin-candidate`、`package-plugin-contribution`、`preflight-plugin-contribution`、`review-plugin-contribution` 和人工确认的 `promote-plugin-candidate` 后进入正式学科模块。

保留文献和锚点文献还可以生成 metadata-only 的 GitHub/Zenodo 科研代码线索，
记录论文 `work_id`、仓库或版本 DOI、release/commit、许可证、checksum 线索和
provider 时间戳。`knowledge_base` 默认选择最新稳定版本并保留论文时期谱系；只有
`reproduction` 模式要求论文关联的精确版本。stars、forks、论文被引量和软件引用量
是分开的采用度/影响度信号，不能证明科学正确性。检索不会下载或执行第三方代码；
归档下载必须经过人工确认、checksum/许可证检查和 fixture 验证后才能考虑晋升。
详见[科研代码来源](docs/research_code_sources.zh-CN.md)。

`workflow_recipe`、`paper_contract` 和 `shared_capability` 留在支撑层；其中可验证的统计、baseline、ablation、split/leakage、引用支撑和复现条件可以回流为 `review_rule_candidate`。全部命令见[CLI 命令参考](docs/cli_reference.md)。

本仓库在 `third_party/` 保存上游快照、来源指针、固定 commit 和许可证说明；随 wheel 运行的 paper-fetch fallback 位于 `draftpaper_cli/_vendor/paper_fetch_skill`。

## 图表、证据与科学写作

### 从确认蓝图生成图表

`plan-figures` 读取已确认的 research plan、claims、cohort、data/method requirements、统计合同和已有证据，生成主图组、supporting/appendix 图和 caption 合同。每组图的首句概括整体科学结论，后续句子逐一解释 panel、cohort、估计量、不确定性和 claim boundary。

`generate-analysis-code` 依据 figure contract 和已绑定能力生成阶段归属代码。执行失败写入 `figure_execution_diagnosis.json/.html`，区分数据缺口、方法缺口、依赖问题、运行错误、结果质量不足和需要用户确认，并推荐对应修复命令。

### 同一证据版本驱动正文

Paper Narrative Engine 读取 Scientific Evidence Registry、result manifest、figure story arc、文献比较矩阵、阶段代码和公式 trace，生成章节证据包与段落目标。Codex 在证据边界内自由写作；写后合同核验数字、cohort、run、模型、指标量纲、引用角色、内部路径和论断强度。

- **Results**：解释主图组和关键表格，并用支撑/附录图完成稳健性、不确定性和边界说明。
- **Introduction**：根据研究问题、研究意义、文献证据和 Results 已确定的贡献组织研究空白。
- **Data**：从 data connector、data inventory、cohort registry 和阶段代码重建来源、样本、变量、预处理和缺失性。
- **Methods**：从 method plugin、真实实现、run manifest、公式 AST 和 figure-code trace 提炼方法阶段，解释核心公式、变量、假设及其与结果图表的关系。
- **Discussion**：将本研究结果与比较文献证据对应，分析机制、创新、不足、外推边界和后续工作。

`record-observation` 只保存已经展示给用户的阶段分析摘要。路径、命令、凭证、manifest 字段和本地文件名留在内部 context。

### 精确 stale 和恢复

<!-- capability:scientific_gates_and_artifact_dag -->
<!-- capability-meta: id=scientific_gates_and_artifact_dag; status=implemented; since=0.30 -->
科学门控、非零退出状态、统一 change taxonomy 和 artifact DAG 共同决定项目可继续的状态。数据、cohort、方法、run、指标、主图或 claim 变化会重开对应科学链；引用局部修订、作者 metadata 和纯展示修改采用更窄的 stale 范围。
<!-- /capability:scientific_gates_and_artifact_dag -->

项目通过 `project_passport.yaml`、`artifact_ledger.jsonl`、`checkpoint_ledger.jsonl`、`integrity_ledger.jsonl` 和 artifact hash 记录阶段、输入、输出、人工确认与恢复理由。`doctor --explain` 和 `diagnose-gate-failures` 用于解释当前状态及下一步。

## 文献、引用与独立审稿

文献阶段保存 BibTeX、reference registry、citation evidence、阅读笔记、单篇摘要和可用 PDF/全文证据。检索结果、用户提供文献和 Zotero collection 都保留来源与选择策略，写作时按 direct support、方法 provenance、数据来源、比较语境和背景分配引用角色。

### 多源文献与本地文档

文献注册表可以在同一个项目中合并在线检索、Zotero、本地文件夹、结构化文件和手工记录。Provider Router 增加了 OpenAlex、PubMed、Europe PMC、DBLP、NASA ADS 等学科入口，并保留原有通用 provider；某个 provider 失败时会记录为降级结果，不会把“未检索到”误写成“没有相关文献”。每条记录都会保留规范化标识符、来源记录、字段级 provenance、去重决策、文件 hash 和逻辑定位信息。

OpenAlex 支持从本地进程环境读取可选的 `OPENALEX_API_KEY`，配置信息不等于实时可用。Semantic Scholar 等通用来源及 OpenAlex、DataCite 等学科来源收到限流时，后续查询只暂缓该来源，等到服务端给出的恢复时间；无有效时间则暂缓至命令结束。其他来源继续。重试前先看 `references/literature_provider_report.json` 或运行 `doctor`；有候选不等于来源覆盖完整。见[来源连接与恢复说明](docs/shared_literature_contract.zh-CN.md#来源连接与恢复)。

本地文献库可以只读登记，不必迁移；也可以选择按 hash 复制附件：

```powershell
draftpaper add-literature-source --project <project> --type local-folder --path <folder> --recursive
draftpaper collect-literature --project <project>
draftpaper reconcile-literature --project <project>
draftpaper review-literature-coverage --project <project>
draftpaper record-remote-parser-consent --project <project> --decision project --service official-agent --document-class published-public
draftpaper parse-literature-document --project <project> --input <paper.pdf> --document-class published-public
draftpaper benchmark-literature-quality --output docs/benchmarks/literature_quality.json
draftpaper benchmark-document-parsers --output docs/benchmarks/document_parser_quality.json
```

材料请求卡在 `awaiting_user`、`outcome_unknown` 或失败状态时，先检查已有材料与服务结果，再预览恢复：

```powershell
draftpaper recover-literature-request --project <project> --request-id <request-id>
draftpaper recover-literature-request --project <project> --request-id <request-id> --apply --packet-hash <reviewed-hash>
```

只有前次结果未知时，第二条命令还必须加 `--acknowledge-duplicate-risk`。应用后重新运行原获取/解析命令；恢复不会修改正文、确认文献或绕过上传授权。超过三次领取不再授权重试，应检查真实失败原因和所用路线，不通过删除请求记录重置次数。

修正文献基础分析时，先准备可审阅提议，再显式应用：

```powershell
draftpaper prepare-literature-analysis --project <project> --work-id <work-id> --request-file qa/analysis-request.json
draftpaper apply-literature-analysis --project <project> --proposal-file <returned-proposal-file> --binding-hash <reviewed-hash>
```

人工准备的请求和阅读清单放在 `qa/`，不要混写进受治理的 `references/` 产物。请求 JSON 包含 `analysis`（需修改的分析字段）及 `dependencies`（各字段实际使用的输入）。例如 `methods` 可依赖 `{ "kind": "field", "work_id": "<work-id>", "field": "abstract" }`；解析/段落依赖使用 Core 返回的 `parse_key` 和段落索引，不能手造定位。prepare 返回受治理的提议路径、预览及 hash；应用不获取全文、不调用 LLM、不替代准入或确认。不要仅为让旧文字显示为有效而补绑定，须先核对其真实证据。

开始解读前登记[阅读清单](docs/shared_literature_contract.zh-CN.md#阅读清单与发布检查)，固定本轮篇目和材料深度。提交解读后，运行 `rebuild-literature-index --project <project>`，查看 `review_publication.reading`；不用再次传入同一清单。

文献确认后，可以先查看可能复用的代码来源，不复制也不执行：

```powershell
draftpaper enrich-literature-code-leads --project <project> --selection-mode knowledge_base
draftpaper inspect-research-code-source --project <project> --candidate-id <id>
```

文献 HTML 索引会区分在线检索、Zotero、本地 PDF、GitHub 和 Zenodo 来源。只有
明确加入 `--include-online` 时才访问公开 provider API；metadata-only enrichment
不会安装或运行仓库代码。

本地 PDF 文件夹以及 BibTeX/RIS/JSON 文件会以 `local_import` 来源保留；在线检索、Zotero、手工记录和继承记录会在 HTML 文献索引及来源筛选器中区分显示。PDF 默认优先使用本地 `pypdf`，复杂排版或扫描文档可以在满足条件时调用官方 MinerU Agent。Agent connector 已随核心 wheel 提供，但不会静默上传：必须先有项目级授权、公开文献类别和服务限制检查。用户提供的 MinerU endpoint 会优先于官方服务。自建 MinerU 和 GPU 部署不由 Draftpaper-loop 安装或运维，只提供通用 endpoint 合同、选型和利弊说明。MinerU 是文档解析器，不是检索引擎或推理模型；解析出的段落必须经过元数据和证据核验，不能因为本地存在 PDF 就自动加入引用。

<!-- capability:cross_discipline_literature_and_document_quality -->
<!-- capability-meta: id=cross_discipline_literature_and_document_quality; status=implemented; since=0.35 -->
文献 loop 会先写入多语言 Query Contract、provider 执行报告、相关性/拒绝报告、角色覆盖报告和一个 `literature_confirmation_packet`，再进入研究蓝图。每个本地或远程解析都会写入 normalized document、parse receipt、work identity 绑定、有限 evidence passages、上下文/token 估算，并在 HTML 索引中分开显示文献来源和解析器来源。`pypdf` 是完整离线路径；MinerU 路由失败时无损回退。
<!-- /capability:cross_discipline_literature_and_document_quality -->

Zotero 示例：

```powershell
$env:ZOTERO_LIBRARY_ID="your_zotero_library_id"
$env:ZOTERO_LIBRARY_TYPE="user"
$env:ZOTERO_API_KEY="your_zotero_api_key"
draftpaper list-zotero-collections
draftpaper search-literature --project <project> --zotero-collection "My Paper References" --zotero-context all --zotero-min-items 20
```

已有 Zotero 文献的本地附件可显式映射，不需要复制或扫描整个库：

```powershell
draftpaper register-zotero-attachment --project <project> --work-id <canonical-work-id> --zotero-key <parent-item-key> --path "<exact-paper.pdf>"
# 移机或改名后，沿用首次返回的 source_id；仅接受相同内容。
draftpaper register-zotero-attachment --project <project> --work-id <canonical-work-id> --zotero-key <parent-item-key> --source-id <registered-source-id> --path "<relocated-paper.pdf>"
```

该操作核对已有 work 与 Zotero 父条目 key，限额读取 PDF 内容 hash；不解析全文、不自动准入或确认。原评分、人工摘要、权限和已有解析保留，内容不同的文件不能冒充“移机恢复”。需要解析时再使用原解析命令；后续共享读取重新核验实际字节与当前权限。

citation audit 位于最终章节和作者补全之后、独立盲评之前。它逐条比较正文 claim、BibTeX metadata、citation evidence、passage、数值、否定和因果方向，指出支撑弱、位置不合适或表述过强的引用。修复优先收紧或重写正文，并保留人工确认的参考文献与 reference coverage。

`review-results-with-discipline-rules` 读取 Results、figure/plugin trace、run output、evidence ID 和复合学科规则，检查指标陈述、样本边界、baseline、ablation、统计量纲、不确定性、拟合/分类标准和图表解释。语义问题进入局部 Results 修订；真实能力缺口回到 result-support 路线。

<!-- capability:completion_audit_and_readme_framework -->
<!-- capability-meta: id=completion_audit_and_readme_framework; status=implemented; since=0.32 -->
最终稿通过 citation audit 后生成冻结的匿名单稿审查包，由两位相互独立的 reviewer 分别检查科学正确性、证据充分性、结构、表达、图表、引用和复现材料。两份报告绑定同一个 manuscript/evidence/bundle hash；critical 或 major finding 进入修订和复审，最终确认绑定最新报告和编译 PDF。
<!-- /capability:completion_audit_and_readme_framework -->

## 最终稿补全、定点修订与发布

一个 `manuscript_completion.yaml` 可以一次补充作者、单位、ORCID、通讯作者、基金、致谢、关键词、短标题、数据/代码可用性、用户确认的新文献和多处章节修订。

<!-- capability:stable_locator -->
<!-- capability-meta: id=stable_locator; status=implemented; since=0.30 -->
LaTeX 行号用于用户定位提示；实际写入同时校验稳定 `paragraph_id`、expected text、occurrence 和 SHA-256。章节重排后可以重新定位，歧义、重复目标或 stale hash 会让整个 packet 回到预览。
<!-- /capability:stable_locator -->

<!-- capability:completion_change_classification -->
<!-- capability-meta: id=completion_change_classification; status=implemented; since=0.32 -->
preview 同时展示用户声明的 change class、系统推断类别、candidate evidence refs 和精确 stale 范围。作者信息、致谢和纯文字润色保持在下游；新增数据来源、已执行方法、科学指标、claim 或图表解释依据当前 evidence refs 重开相应科研或写作阶段。
<!-- /capability:completion_change_classification -->

<!-- capability:manuscript_completion_transaction -->
<!-- capability-meta: id=manuscript_completion_transaction; status=implemented; since=0.30 -->
补全流程先生成统一 diff、候选 LaTeX 和候选 PDF；用户接受后原子 apply。Apply 重新核验 packet、project revision、source map、evidence snapshot 和 before hash，并写入 rollback receipt 与 exact-text user lock。
<!-- /capability:manuscript_completion_transaction -->

```powershell
draftpaper prepare-manuscript-completion --project <project>
draftpaper preview-manuscript-completion --project <project> --input manuscript_completion.yaml
draftpaper apply-manuscript-completion --project <project> --packet-id <id> --packet-hash <sha256>
draftpaper review-final-manuscript --project <project>
draftpaper confirm-final-manuscript --project <project> --release-hash <sha256>
```

发布顺序为：作者补全与定点修订 → 最终 citation audit → 两位独立盲评 → 完整性与编译验证 → release hash 确认。完整格式见[最终论文信息补全与精确修订](docs/manuscript_completion.zh-CN.md)。

## 安装、Agent 与日常操作

### 安装档位

<!-- capability:minimal_install_cost_risk_release -->
<!-- capability-meta: id=minimal_install_cost_risk_release; status=implemented; since=0.31 -->
- `pip install -e .`：minimal 控制面、项目状态、参考文献和基础 PDF/图像检查。
- `pip install -e ".[plotting]"`：真实论文常用的 NumPy、pandas、Matplotlib 等绘图与分析入口。
- `pip install -e ".[fulltext]"`：增强 PDF/全文提取。
- `pip install -e ".[mineru-agent]"` 或兼容旧名的 `.[mineru]`：不安装本地模型；官方 Agent connector 已在 core 中。只有需要用户自建 endpoint 时，才由用户在 Draftpaper-loop 外部安装和部署本地 MinerU。
- `pip install -e ".[mcp]"`：本地 stdio MCP。
- `draftpaper doctor --json`：识别当前档位、缺失模块和恢复命令。
- `draftpaper token-report --project <project>`：汇总已有 token/cost receipt。
<!-- /capability:minimal_install_cost_risk_release -->

维护者的 `python tools/verify_wheel_install.py --wheel <wheel>` 会在创建安装环境前逐字节核对包内全部 Core 运行时/资源与当前源码，拒绝已删除模块、旧内容、重复或越界条目。反复本地打包时应使用独立的新构建目录，不能仅凭版本号、安装成功或少量文件一致判断候选可发布。

复杂图表后端使用 `.[plotting-full]`。日常任务优先让 Agent 读取 `status` 并调用 `run-pipeline`；调试和恢复常用：

```powershell
draftpaper status --project <project>
draftpaper doctor --project <project> --explain
draftpaper run-pipeline --project <project>
draftpaper detect-artifact-drift --project <project>
draftpaper sync-artifact-stale --project <project>
draftpaper diagnose-gate-failures --project <project>
draftpaper run-integrity-gate --project <project>
draftpaper audit-citations --project <project> --final
draftpaper assess-publication-readiness --project <project>
```

Agent 也可使用 `start`、`status`、`continue`、`review`、`revise`、`doctor` 和 `recover` 工作流宏，组合完成项目创建、阶段推进、审查、修订、诊断与恢复；参数和写入边界见 [CLI 命令参考](docs/cli_reference.md)。

Python API 提供与 CLI 相同的证据语义入口，包括 `resolve_result_evidence`、`build_scientific_evidence_registry`、`validate_figure_semantics`、`create_evidence_snapshot` 和 `submit_section_draft`。MCP 是 CommandSpec/CLI handler 的受控投影，用于本地 Agent 集成。

<!-- capability:command_schema_quality_contracts -->
<!-- capability-meta: id=command_schema_quality_contracts; status=implemented; since=0.31 -->
CommandSpec、schema registry 和质量合同构成统一命令控制面，声明风险、输入、输出、写入范围、联网行为和人工检查点。自动生成的参考文档来自同一 registry，README 只保留用户常用路径。
<!-- /capability:command_schema_quality_contracts -->

| 需要了解的内容 | 文档 |
|---|---|
| 命令、参数、输入输出和风险 | [CLI 命令参考](docs/cli_reference.md) |
| 完整 Python、系统运行库和 LaTeX 论文生产部署 | [环境部署手册](docs/environment_deployment.zh-CN.md) |
| minimal、plotting、fulltext、MCP | [安装档位说明](docs/install_profiles.zh-CN.md) |
| 写入、联网和人工确认边界 | [命令风险矩阵](docs/command_risk_matrix.md) |
| 项目 token 与费用 receipt | [Token 与费用报告](docs/token_cost_reporting.zh-CN.md) |
| 最终作者补全和段落定位 | [最终论文补全指南](docs/manuscript_completion.zh-CN.md) |
| DPL schema、项目状态和 artifacts | [DPL Schema](docs/DPL_SCHEMA.md) |

## 项目目录、证据合同与工程边界

```text
draftpaper_cli/                    核心 Python package、CLI、状态与证据合同
draftpaper_cli/discipline_modules/ data connectors、method templates、review rules
draftpaper_cli/_vendor/            wheel 内运行时后备
codex_skills/draftpaper-workflow/  Codex workflow skill 与 Agent 合同
docs/                              使用指南、schema、审计和自动生成参考
tests/                             单元、对抗、wheel、跨平台和发布回归
third_party/                       上游快照、来源指针、许可证和 provenance
projects/                          本地论文项目，默认由 git 忽略
```

单篇项目中，数据收集、清洗和 cohort 构建代码归 `data/`；模型、统计、验证和制图代码归 `methods/`；`results/` 保存图表、表格和 metadata；`writing/`、`citation_audit/`、`review/` 和 `latex/` 保存正文、核查、审稿和最终 PDF。大型数据集可以保留在原位置，通过私有 locator、只读指纹和 manifest 连接，流程产物继续归属论文项目。

每个写入命令在执行前后核对声明写集，并通过 state revision、项目锁、artifact hash 和 transaction receipt 保护项目。MCP capability token、程序白名单、路径限制、网络策略和日志脱敏用于约束应用层行为。公网多租户隔离、账号系统和托管计费属于独立产品工程边界。

运行基础验证：

```powershell
python tools/validate_capability_truth_matrix.py
python -m pytest tests/test_capability_truth_matrix.py
python -m pytest
python -m build
```

## 贡献者、许可证、商业使用和联系方式

Draftpaper-loop 欢迎可复用的学科模块贡献，尤其是数据 connector、方法模板、审稿规则、fixture，以及可以从真实项目中泛化出来的工作流经验。贡献内容不应包含私有路径、账号凭证、原始数据或项目专属结论。

当前贡献者：

- 谢锦晖：负责 Draftpaper-loop 整体框架构建，包括参考文献、数据方法审核、结果输出等审核机制、回退机制，以及深度学习、天文学、地理科学的学科模块贡献。
- 陈维：天文学科模块的补充和相关验证生成。

Draftpaper-loop 以 source-available 形式开放给非商业科研、评估、教学和个人论文工作流使用。商业使用、付费服务、SaaS 部署、企业部署、转售，或集成到商业产品中，需要事先获得项目开发者的书面授权。

赞助或打赏只用于支持项目维护，不自动授予商业使用权。商业使用仍然需要单独获得事先书面授权。

Draftpaper-loop 使用 DPL schema family 表示本地优先论文 loop 状态，包括 project passport、stage manifest、citation evidence、run manifest、result manifest、artifact hash、claim trace 和 loop event。

当前非商业 source-available 条款、归属声明、商业授权范围、项目名称/商标政策、公开 schema 身份和合规边界见 [`LICENSE`](./LICENSE)、[`NOTICE`](./NOTICE)、[`COMMERCIAL_LICENSE.md`](./COMMERCIAL_LICENSE.md)、[`TRADEMARK.md`](./TRADEMARK.md)、[`COMPLIANCE.md`](./COMPLIANCE.md)、[`docs/DPL_SCHEMA.md`](./docs/DPL_SCHEMA.md) 和 [`docs/FORENSIC_FINGERPRINTING.md`](./docs/FORENSIC_FINGERPRINTING.md)。

如需商业授权，请联系：[xiejinhui22@mails.ucas.ac.cn](mailto:xiejinhui22@mails.ucas.ac.cn)。

个人主页：[https://xiejhhhhhh.github.io/Jinhui_profile/](https://xiejhhhhhh.github.io/Jinhui_profile/)

第三方组件保留各自许可证。

## 打赏

开发不易，赞助点tokens费吧！！！

<p align="center">
  <a href="https://xiejhhhhhh.github.io/Draftpaper_loop/support/"><strong>打开交互式支持页 / Open the interactive support page</strong></a>
</p>

<table align="center">
  <tr>
    <td align="center">
      <img src="./docs/assets/donate_wechat_clean.png" alt="微信支付二维码" width="190"><br>
      <strong>WeChat Pay</strong><br>
      微信支付
    </td>
    <td align="center">
      <img src="./docs/assets/donate_alipay_clean.png" alt="支付宝二维码" width="190"><br>
      <strong>Alipay</strong><br>
      支付宝
    </td>
    <td align="center">
      <img src="./docs/assets/donate_paypal_clean.png" alt="PayPal 二维码" width="190"><br>
      <strong>PayPal</strong><br>
      国际支持
    </td>
  </tr>
</table>

打赏只支持项目维护，不代表商业授权。

## Star History

  <img alt="Draftpaper_loop GitHub star history snapshot" src="./docs/assets/star-history.svg" />
</a>

该图表是基于 GitHub 星标时间戳生成的仓库内快照，数据截至 2026-08-04 UTC。点击图表可打开 [Star History](https://www.star-history.com/?repos=xiejhhhhhh%2FDraftpaper_loop&type=date&legend=top-left) 查看交互版本。

## 最近更新

这里按能力里程碑合并小版本与补丁更新；完整逐版说明保存在[历史更新归档](docs/release_history_through_v0.43.2.zh-CN.md)。历史版本的测试数量和验证状态仅描述当时的发布，不代表当前全部功能的验收结果。

### 框架更新（2026-09-23 至 2026-11-30）

- **默认按研究用途检索。** 根据项目 idea 和相符的研究蓝图分开找直接实证与方法背景，只有范围不清时才请用户纠正。分别核查主题锚点和论文实际做过的研究；题名、计划或既往工作不能补足直接实证。报告区分缺锚点、缺材料和来源覆盖不完整。
- **来源与身份核验。** 分组检索保留提供方原始排序，在既有预算内跨组分配核验机会，复用符合条件的 arXiv 别名。保留 OpenAlex 作品标识和限流状态，符合条件的方法检索可用 DataCite。书目去重不等于 PDF 版次核验或引用准入。
- **PDF 摘要与附件绑定。** 本地和 Zotero 附件按作品与文件哈希精确登记；同字节重定位可复用记录和解析，显式换版保留旧回执但不沿用旧证据。只有摘要边界、文献身份及显式选定的版次可核验时，才写入真实摘要。否则保留书目并标为待补材料，不用首页截断或题名凑证据。
- **受控补全文。** 已知作品和符合条件的待材料候选共用逐篇获取及解析回执。联网和远端解析仍须授权；远端结果未知与本机回退可读分开记录。重试须先审阅恢复请求，恢复操作本身不获取、不解析。
- **一个文献主账，两种阅读视图。** 独立工作台 `references/review/index.html` 和详细索引共用作品、来源、评分与证据。双语工作台保留稳定编号、期刊指标、折叠证据和已核验 PDF 入口；明确排除项集中在底部，AI 初筛，人工仅纠正异议。按版本保全解读和经审阅的译文，缺项或过期字段如实显示；重建会复核已保存的阅读清单，不静默删除已核验内容或调用模型。
- **可选 Learn 共享。** Core 保持独立。显式连接可按权限复用元数据、可定位段落和逐字段已接受分析；文献主账由 Core 维护，教学笔记和进度由 Learn 保存。可阅读或获准作方法背景引用，不等于科研确认。
- **证据审阅与项目保护。** `author_edit` 支持集中修改后对账，`live` 仍即时路由。核心证据在本轮工作齐备后集中呈交一次决定，并用文字说明变化。文献更新使用可恢复事务；回滚保护未归属的作者编辑和扩展产物，日常 `status` 不遍历 PDF 文献库。
- **稿件与编译。** Methods 获得精简的方法写作合同；补齐 `elsarticle` 模板，在组稿、作者补全预览和匿名审阅时携带补充表依赖，盲审包不披露内部证据账本。
- **工程与验收。** CLI 清单增至 295 条，并同步 schema、工作流 Skill 和生成的参考文档；`bibtexparser` 使用兼容的 1.x API。分层 CI 保留通用检查，高风险改动进入全量矩阵。本地定向检查和封存回放不等于真实在线召回、全文覆盖或 Learn 联合验收通过。见[共享文献合同](docs/shared_literature_contract.zh-CN.md)。

### v0.43.0-v0.43.2（2026-08-31 至 2026-09-02）-- 文献准入、研究合同与环境交接

- 候选文献通过 hash-bound packet 明确接受、排除或延期，补齐活动文献集合、共享证据和 checkpoint 连续确认。
- 明确研究计划表格合同与双语审阅包，改善可行性恢复、派生输出识别和复合学科配置合并；天文学/时域专用语义归入对应插件，避免泄漏到其他学科。
- 统一运行时兼容约束、安装档位和 clean-clone 交接说明；Windows 部署覆盖 Python、系统 Git、Visual C++ x64 与私有 MiKTeX，修复 MiKTeX 包预热与 `plainnat.bst` 检查，并完成隔离论文编译验收。

### v0.42.0-v0.42.2（2026-08-23 至 2026-08-29）-- 统一审阅包与论文生产环境

- 研究计划使用版本化双语 `HumanReviewPacket`；待办未完成时集中报告阻断项，同一有效修订复用审阅包，科学变化才请求新的确认。
- checkpoint v6 将作者决定页与 JSON-first 技术审计分开；受保护命令明确决定类型、权限和回执，技术 HTML 按需生成。
- 补齐 Python 3.10 兼容性、只读环境诊断、Windows 部署脚本和双语手册；隔离验证 pypdf、XeLaTeX/pdfLaTeX、BibTeX、引用解析及有效 PDF。

### v0.41.0-v0.41.1（2026-08-23）-- 可读科学确认与连续性

- checkpoint v5 引入 `HumanDecisionBrief`、阶段活动范围、图表与论断映射及双语可读性检查。
- 分离科学、审计和呈现身份：普通 HTML/PDF 重建沿用有效确认；指标、样本、方法、分析规格或图表语义变化重新请求科学确认。
- 加固 cohort-aware 证据冲突识别、重复证据定位与匿名展示样例，并为旧包提供只读迁移审计和 shadow 检查。

### v0.40.0 与 2026-08-18 文献加固 -- 多源保全、身份核验与按需全文

- 在线、Zotero、本地 PDF、结构化文件和手工文献默认增量合并，保留 work identity、来源、评分和摘要；缺失评分与科学零值分开显示，索引和详情页共享离线中英文切换。
- Query Contract v3 使用主题实体、学科、方法与多语言锚点；对称学科冲突检查防止天文学/生态学等误召回，通用词不能单独通过相关性门禁。
- 默认先核验 DOI/标题/作者/年份，再按证据需要补全文并重新评估相关性；本地解析结果绑定 work identity 与 evidence passages。歧义、错误和历史 orphan 不进入活动引用池，隔离操作支持预览、哈希确认和回滚。

### v0.37.1-v0.39.0（2026-08-11）-- 委托审查与跨修订一致性

- WorkflowTrace 与阶段活动包记录读取、分析、生成、修改、复用和验证，确认页集中展示阶段成果、变化、阻断项与恢复路线。
- 引入 manual/balanced/delegated 审查模式和显式 Agent 授权；C1/C2 可在合同允许范围内委托，C3 科学决定、最终稿与发布仍由用户确认。
- CanonicalFactRegistry、不可变科学基线和修订周期区分数值冲突、不可比较结果及范围外修改，并统一源码、wheel、Skill、schema 和发布身份。

### v0.35.1-v0.37.0（2026-08-03）-- 代码来源与确认点透明度

- 文献同步发现 GitHub/Zenodo metadata-only 代码线索，保留 DOI 版本谱系、许可证、provider receipt 和 work identity；采用度与引用量用于排序，知识库和严格复现模式采用不同版本策略。
- 下载归档须通过授权、checksum、路径/压缩安全、许可证和静态检查后才能进入插件候选；发现与检查阶段不执行第三方代码。
- 确认点提供中文阶段总结及项目相对/绝对路径；运行时握手、语义漂移对账、Ruff no-new-debt、源码/wheel/Skill/schema 一致性及发布审计保护工作流。

### v0.33.2-v0.35.0（2026-08-03）-- 全学科检索与 PDF 证据

- 修复检索开关、候选数量和 fallback 主题锚点，按语言与学科规划 provider，基于内容评估相关性和文献角色覆盖。
- 统一 PDF 解析结果、页/块 evidence passages、上下文预算、成本回执与 work identity。pypdf 默认可用；MinerU 在授权和质量条件满足时升级，自建 CPU/GPU 仅提供 endpoint 合同与部署建议。
- 发布验证覆盖多学科冻结主题、不同 PDF 版面、解析路由、wheel、安装档位和来源审查；fixture 不等于真实在线检索表现或科研证据。

### v0.32.1-v0.33.1（2026-07-19 至 2026-07-25）-- 作者补全、路线绑定与扩展 ABI

- `v0.32.1-v0.32.2` 引入能力真值矩阵与作者补全 shadow 校准；`v0.33.0` 启用 strict 分类，预览提供类别核验、影响范围及 evidence-ref 建议。
- Result Support v3 使用当前绑定证据，收窄或补强路线必须绑定同一 checkpoint；当前按整单 checkpoint 决策，多 claim 分治仍是后续能力。
- 引入 `dpl.extension` ABI、capability、entry-point、工作流事件、写入范围和回执合同，明确 Core、Pack 与社区扩展边界。

### v0.31.1-v0.32.0（2026-07-18）-- 框架整理与发布文档

- 整理模块职责、命令入口和服务边界，补齐自动生成 CLI 参考、安装档位、命令风险及 token/费用报告。
- 对齐包、源码、wheel、Skill 和 release manifest 身份，以跨平台、跨学科合同回归及完成审计约束发布声明。

### v0.28.1-v0.31.0（2026-07-17 至 2026-07-18）-- 事务化证据与精确修订

- 建立 artifact DAG、统一 CommandSpec、写集和事务回执，精确传播 stale，并以明确退出状态暴露科研失败。
- 最终作者补全采用 preview/apply 事务、稳定段落定位与同一候选哈希；作者信息、引用、定点修订和 LaTeX 输出进入一致的发布检查。
- 通过独立审稿、期刊模板、跨平台 wheel 和 release-hash 合同连接真实证据到最终 PDF。

### v0.26.1-v0.28.0（2026-07-16）-- 可执行科研语义与恢复

- 将 claim、cohort、run、estimand、统计验证和图表 panel 语义纳入可执行合同，区分不可比较结果与证据冲突。
- 以局部失效、精确恢复、图表代码追踪及可复现审稿材料减少无关阶段重跑。

### v0.23.0-v0.26.0（2026-07-12 至 2026-07-14）-- 项目隔离与科研运行时

- 引入独立项目工作区、原生恢复和单稿独立审查；以 wheel 回归检查真实安装后的运行能力。
- 安全科研运行时、真实可运行插件和薄型 MCP 连接 Agent 与正式 CLI 合同。
- 研究蓝图集中确认研究问题、claims、数据与方法，统计验证按任务设计选择，防止将模板结果当作项目证据。

### v0.21.0-v0.22.8（2026-07-11 至 2026-07-12）-- 论文叙事与运行真值

- Paper Narrative Engine、章节证据包、自由写作和 Scientific Editor 从阶段代码、公式、图表及文献组织科学叙事。
- 加固图表/正文质量合同和 run/cohort 证据语义；运行真值与状态内核保持正文、图表和来源一致。

### v0.18.1-v0.20.2（2026-07-10 至 2026-07-11）-- 学科插件与结果支撑

- 建立数据连接器、方法模板、review rules、manifest 驱动的插件注册和复合学科执行账本。
- Result Support 提供论断收窄与数据/方法补强路线；project-local 审计、AcademicForge/GitHub 候选及第三方 Skill 转换补齐能力缺口。
- Results 后执行学科与语义审查；mock/fixture 和能力救援记录保留明确证据边界。

### v0.16.1-v0.17.7（2026-07-07 至 2026-07-10）-- 自由写作与证据保护

- 加强章节写作、图表合同、科研证据语义与回归检查；允许更自然的正文组织，同时约束结果与论断的支撑关系。

### v0.14.0-v0.15.12（2026-06-24 至 2026-07-06）-- 学科扩展与引用核查

- 引入学科插件、数据连接器、阶段证据优先 loop、引用核查与修复，并完善 CLI 和源码可见的使用边界。

### v0.11.0-v0.13.1（2026-06-21 至 2026-06-24）-- 发表就绪度与阶段代码

- 发表就绪度检查和学科统计救援连接审稿反馈、数据获取、方法重建与 stale 恢复；阶段归属代码和图表策略增强可追溯性。

### v0.7.0-v0.10.0（2026-06-15 至 2026-06-18）-- 文献、观察与科研绘图

- Zotero 导入保留用户选定文献与来源信息；数据/方法写作基于观察记录，避免在正文堆砌命令和本地路径。
- 科研绘图、公式、图表引用及正文质量检查进入主流程，图表必须包含可核验的科研内容。

### v0.1.0-v0.6.0（2026-06-09 至 2026-06-11）-- 论文项目与科研 loop 地基

- 建立项目目录、文献检索、期刊模板、研究计划和各章节写作，方法执行、结果有效性与 LaTeX 编译形成基础流程。
- 引入 Passport、artifact/hash 追踪、stale 传播、完整性门禁、审稿诊断及修订路由，并确立 Draftpaper-loop 的循环工作方式。
