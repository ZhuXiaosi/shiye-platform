# HANDOFF · 编制通（事业单位招聘数据平台）

> 新会话读这一份即可续接，不需要重新摸排。最后核对：2026-12-30。

## 1. 现状一句话

纯 Python 3 标准库 + SQLite 的单体应用：`server.py` 提供检索 API 并托管前端，`tools/build_static.py`
把库导出成静态快照，已发布到 `traesite.cn`。库里**只有真实采集数据**（演示数据已全部移除，也不再自动灌入），
当前仅有南京一个城市有数据。

## 2. 快速上手

```bash
# 启动服务（默认 8000；PORT 可覆盖；QUIET=1 关闭访问日志）
python3 server.py

# 冒烟
curl -s "http://127.0.0.1:8000/api/meta" | head -c 400
curl -s "http://127.0.0.1:8000/api/search?city=%E6%89%AC%E5%B7%9E&year=2026&page_size=2"

# 导出静态快照 → build/public/{index.html,styles.css,app.js,data.json}
python3 tools/build_static.py
```

`bootstrap()` 只建库，不再写入任何演示数据；`/api/seed` 已停用（返回 410）。
没有测试套件，验证靠上面的冒烟命令。

## 3. 代码地图

| 文件 | 职责 | 关键位置 |
|---|---|---|
| `server.py` | HTTP 服务、路由、静态托管、采集锁 | 路由 `do_GET` 57-104 / `do_POST` 106-132；中文查询串乱码修复 `_repair_query` 24-32；静态兜底回 `index.html` 135-152 |
| `core/db.py` | 建表与连接（每线程复用）、任务表读写 | `SCHEMA` 20-117；`scope_stats` 202-224 |
| `core/query.py` | 检索/筛选/分面/排序/详情 | `get_meta` 10-79；`search` 129-245；`position_detail` 282-309 |
| `core/fill.py` | **招满计算引擎**（口径唯一来源） | `unit_key`/`_norm_code` 22-31；`match_hires` 51-71；`apply_fill` 74-123 |
| `core/normalize.py` | 学历/应届/专业大类/岗位类别归一化、姓名脱敏 | `MAJOR_RULES` 12-31；`edu_level` 46-53；`detect_kind` 112-120 |
| `collectors/pipeline.py` | 采集管线：入口页/栏目翻页→公告详情→附件 xlsx/xls→入库 | 表头规则 16-44；列映射 `_match_score`/`_map_columns` 47-84；`find_header` 87-99；`table_to_*` 132-273；`collect` 326-504；`probe` 506-519 |
| `collectors/fetcher.py` | 抓取 + 按 URL 哈希落盘缓存（`data/raw`，TTL 24h）、gzip、防爬识别 | `fetch` 61-114；防爬标记 25 |
| `collectors/registry.py` | 城市数据源注册表（入口页、栏目列表、`page_url_template` 翻页、公告上限） | `SOURCES` 9-94 |
| `collectors/htmlparse.py` / `xlsx.py` / `xls.py` | 轻量 HTML 表格/链接/附件解析；zipfile 手写 xlsx 读取 + 合并表头；OLE2/BIFF8 手写 xls 读取 | `xlsx.read_workbook`、`xls.read_workbook`、`merged_header` |
| `web/*` | 单页前端（原生 JS，无框架）：省份/城市/年度、条件自查、分面筛选、详情抽屉、采集弹窗 | `staticSearch` `app.js:41-148`、`renderDrawer` 620-712、`showAbout` 725-747 |
| `tools/build_static.py` | 导出 `data.json` + 注入 `window.STATIC_MODE` | `export` 28-65；`build` 68-102 |

## 4. 数据模型与口径

表：`announcements` / `positions` / `hires` / `applications` / `collect_jobs`。
`data_origin` 目前只剩 `live`（`demo` 已全部清除，前端保留该分支但不再触发）。

招满口径（`core/fill.py`，公式在详情抽屉里原样展示）：

```text
缺口   = 招聘人数 - 实际拟聘人数
招满率 = 实际拟聘人数 / 招聘人数
已招满   hired >= plan
部分招满 0 < hired < plan
未招满   hired = 0 且该单位已发布拟聘用公示
待公示   hired = 0 且该单位尚未发布拟聘用公示
```

「该单位是否已公示」由 `query._classify` 判定：存在该单位的拟聘记录，或公示标题里出现该单位名。
两者都没有时保持「待公示」，不再因为「同城别的单位发过公示」而误判成「未招满」。

拟聘按「单位 + 岗位代码」匹配，代码缺失退化为「单位 + 岗位名称」，单位名带后缀做互包含兜底。
「我的学历 / 我的身份」用**可报口径**：本科包含要求大专及以下的岗位；非应届包含「不限应届 + 仅社会人员」。

## 5. 数据现状（2026-12-30 核对）

| 城市 | 年度 | 来源 | 岗位 | 计划人数 | 拟聘 | 备注 |
|---|---|---|---|---|---|---|
| 南京 | 2027 | live | 313 | 678 | 0 | 2027 拟聘公示尚未发布（12-30 核实），故全部落「待公示」；公告口径 677 人 |
| 南京 | 2026 | live | 21 | 0 | 95 | 3 份招聘公告 + 13 份拟聘公示；源表招聘人数多为 0（长期招聘/不限），计划人数合计因此为 0 |
| 扬州 | 2026 | live | 99 | 0 | 0 | 正确域名是 `hrss.yangzhou.gov.cn`；列表页 JS 渲染，靠 `seed_urls` 直采公告；岗位表「招聘人数」是公式且缓存值为 0，公告正文也没写总人数 |
| 盐城 | 2026 | live | 443 | 0 | 0 | 正确域名是 `jsychrss.yancheng.gov.cn`（rsj 子域已 502）；统一招聘岗位表 xls 可解析，招聘人数同样是公式缓存 0，公告口径 611 人 |
| 淮安 | 2026 | live | 0 | 0 | 41 | 栏目共 14 条招聘/公示，附件全是「面试名单 / 拟聘名单」形态，岗位表未发布；名单不当岗位入库 |
| 常州 / 南通 / 苏州 / 泰州 | — | — | 0 | 0 | 0 | 南通抓到 2 条公告但附件是 .doc；常州为 JS 站点；苏州、泰州（及旧 rsj.yangzhou）不可达 |

合计 876 岗位、678 计划人数、136 条拟聘、0 条报名统计。演示数据已于 2026-12-30 全部删除，且不再自动灌入。
采集入口已改为「入口页 + 栏目翻页」（南京 18 条候选，之前只有 5 条）；`collect_jobs` 记录会随每次采集新增。

计划人数口径兜底：岗位表「招聘人数」是公式、缓存值为 0 时，从**招聘公告正文**抽「公开招聘 X 名」，
存进 `announcements.claimed_total`（取该城市该年度的最大值，避免统领公告与下属单位公告重复求和），
界面在「招聘人数合计」卡片下补一行「公告称共招 X 人」。当前盐城 2026 = 611、南京 2027 = 677；
扬州公告正文完全没有人数，只能保持「若干」。

## 6. 部署

- 站点 ID：`37sszj867075g654p1l`，访问地址 `https://37sszj867075g654p1l.traesite.cn`
- 类型 **StaticWeb**，当前版本指向 deployment `dep_6b3449a04577c6c5f7c2a741`，assets 486,189 字节
  （与本地 `build/public` 字节数一致，线上就是当前代码的快照）
- 源目录：部署记录里写的是 `/workspace/shiye-platform`，现在仓库根在 `/workspace` —— 重新部署以当前目录为准
- 发布步骤：`python3 tools/build_static.py` 后，用 deployment 插件 CLI 上传 `build/public`：

```bash
TRAE_DEPLOY=/data/user/plugins/trae-remote-official/deployment/0.0.59/skills/deployment/scripts/trae-deploy
sh "$TRAE_DEPLOY" deployments create --site-id 37sszj867075g654p1l \
  --title "<标题>" --description "<改动说明>" --type static-web \
  --source-dir build/public --execution-config <内容为 {} 的临时文件> --app-tags <tag>
```

操作前先读插件 `skills/deployment/references/static-web.md`（`--execution-config` 要求写 `{}`；
上传前会生成 `manifest.json`，不要手工创建）。

## 7. 已知坑（按优先级）

1. **2027 拟聘公示还没有**：南京 2027 的 313 个 live 岗位 `hires=0`，不是采集失败，而是公示尚未发布
   ——12-30 核实该栏目（`/njsrlzyhshbzj/214/228/`）共 3348 条，最新 60 条里 4 份拟聘公示全是 2026 年，
   而 2027 招聘公告 12-28 才发布。公示上线后重跑采集即可，在此之前 2027 全部落「待公示」属正确结果。
2. **检索逻辑两份实现**：服务端 `core/query.py:129-245` 与前端静态模式 `web/app.js:41-148` 各写了一遍，
   导出侧 `tools/build_static.py` 还复刻了字段裁剪（`p.pop("formula")` 等）。改筛选/排序/分面必须同步，
   否则线上快照与本地 API 口径漂移（目前 `build_static` 只导出全量，过滤全在前端做）。
3. **部分域名在部署网络不可达**：扬州 `rsj.yangzhou.gov.cn`、苏州、泰州（见 `registry.py` 的 note），
   `fetch` 抛 `FetchError`，任务直接 `failed`。需要备用入口或换网络重试。
4. **`data/app.db` 直接入库**：二进制文件进 git，多人协作易冲突；WAL 文件未跟踪。
   `data/raw/`、`build/` 已忽略。
5. **`shiye-platform-source.zip` 也在仓库里**，与源码重复，可删。
6. **静态站点不支持在线采集**：`staticApi` 会拒绝 `/api/collect`、`/api/probe`，这是设计如此，
   不要当成 bug 修。
7. 采集是同步阻塞 + 全局锁（`_collect_lock`），长任务会占住一个线程，前端只能等返回。
8. **单位名粒度不一致时匹配不到**：招满状态已改成「按单位」判定（`query._classify`：有该单位的拟聘记录，
   或公示标题里出现该单位名，才算已公示），但岗位表里的「招聘单位」常是学院/科室（如 `人文学院`），
   而公示标题写的是学校（如 `南京晓庄学院`），这类岗位会停在「待公示」。要更准，需要把岗位表里的
   主管部门/单位层级与公示单位做一次名称归并。

9. **淮安没有岗位表**：栏目里 4 份「统一公开招聘」公告的附件都是面试名单/拟聘名单（表头含姓名、成绩、排名），
   按岗位入库会产生大量重复垃圾行，已在 `pipeline.looks_like_name_list` 拦截（仅对 recruit 生效）。
   真正的「岗位表」要么在未采集的公告里，要么只在 PDF 中。
10. **南通附件是 .doc**：`公开选聘工作人员岗位表.doc`，标准库不解析旧版 Word，`unsupported` 计数 +1 后跳过。
11. **xls 里的「招聘人数」常是公式**：扬州、盐城的岗位表由 WPS 导出，人数列是 `FORMULA` 记录且缓存值为 0，
    标准库读到 0 → `parse_plan` 回落为 1，但合计仍显示 0（界面按 0 显示「若干」）。已核实这两份文件都是单 sheet、
    无隐藏表、公式缓存里没有可用数字，跟进公式引用拿不到真值；现改为从公告正文抽总人数兜底（见第 5 节），
    岗位级人数仍然缺失，所以岗位招满率只能停在「待公示」。
12. **「其他」「备注」列容易整列漏读**：扬州把应届要求写在「其他」列，盐城写在「其他条件」，早期只认「其他条件/其他要求」，
    导致应届口径全落成「不限应届」。现 `other` 已覆盖「其他」「备注」，且每次解析都会把未映射表头写进日志，
    遇到新城市先看日志里有没有 `表头未映射列`。
13. **用户本地下到的附件是 DRM 加密的**：扬州岗位表用亿赛通 E-SafeNet 透明加密（文件头含 `E-SafeNet`/`LOCK`），
    浏览器下载后本地无法直接解析；服务端抓取到的是明文 OLE2，解析不受影响。
14. **扬州列表页是 JS 渲染**：`hrss.yangzhou.gov.cn/yzrsks/sydwzp/index.html` 只有 5 KB 骨架，
    列表由 `unitbuild.js` 现场渲染，抓不到链接。现用 `registry.seed_urls` 直接登记公告详情页，
    新增公告需要人工补 seed。盐城的 `rsj.` 子域已 502，正确域名是 `jsychrss.yancheng.gov.cn`。

## 8. 待办候选

- 定位淮安的岗位表公告（或在 registry 补其它栏目），让淮安有岗位数据
- 排查盐城「443 个岗位」与公告「611 人」的差额（是否有公告未采到，或岗位表分批次）
- 支持 .doc 附件解析，或为南通换一个挂 xlsx 岗位表的入口
- 2027 拟聘公示上线后重采（当前不存在，见 7.1；现在栏目翻页可自动发现，重跑采集即可）
- 扬州重试 / 备用入口 / 镜像源，让至少一城有 live 数据
- 扩充 `registry.py` 到更多设区市，验证解析规则泛化
- 跨年对比、单位维度聚合（招满情况按单位、按主管部门）
- 详情深链（hash 路由，便于分享单个岗位）+ 结果 CSV 导出
- 提交流程脚本化：`build_static` + `deployments create` 一条命令
- 下沉一份共享筛选规则（导出 JSON 或生成 JS），消除三处漂移

## 9. 约定

- **不引第三方依赖**，只用标准库；前端不引框架/CDN。
- 中文注释与文案；姓名一律经 `normalize.mask_name` 脱敏，不存考生敏感信息。
- **不放演示数据**：库里只允许真实采集数据（`data_origin='live'`），没有数据的城市就显示空结果；
  `seed/demo_data.py` 已删除，`bootstrap()` 不再灌数据，`/api/seed` 返回 410。
- 提交信息沿用现有风格：`feat:` / `fix:` + 中文描述。

## 10. 变更记录

- 2026-12-30　计划人数兜底：`announcements` 新增 `claimed_total`（公告正文「公开招聘 X 名」），
  `pipeline.claimed_total` 在采集招聘公告时抽取，`db.scope_stats` / `query.search` / 静态导出都带上该字段，
  界面在「招聘人数合计」卡片下提示「公告称共招 X 人（岗位表未填人数）」。盐城 2026 = 611、南京 2027 = 677（扬州无）。

- 2026-12-30　`description` 补「拟聘工作简介」（扬州表头的写法），并把岗位描述也纳入合并单元格向下沿用；
  现在三个城市的岗位描述覆盖率都是 100%（扬州 99/99、盐城 443/443、南京 334/334）。

- 2026-12-30　「备注」纳入 `other` 关键词；新增 `unmapped_headers`，每张岗位表解析后把没被认领的表头写进采集日志
  （形如 `表头未映射列：序号、单位代码、开考比例…`）。日志上线当天就抓到一处误配：盐城的父表头
  「招聘条件 学 历」被 `招聘条件` 关键词整段吃掉，`other` 指到了学历列，已从关键词里移除父表头。
- 2026-12-30　表头匹配改为按空格切段逐段比较，`招聘条件 其他资格条件` 这类多级表头现在能命中子列
  （南京 `other_req` 从「备注」改回「其他资格条件」，另有 5 条岗位因资格条件含工作经历转为「仅社会人员」）。

- 2026-12-30　修复应届口径：`other` 字段补上「其他」关键词，`fresh_policy` 同时读「招聘对象」与「其他」两列
  （扬州 61 条由「不限应届」纠正为「应届限定」）。命中率变化：扬州 应届 61 / 不限 37 / 仅社会 1。

- 2026-12-30　接入扬州、盐城：扬州改用 `hrss.yangzhou.gov.cn` + `seed_urls`（列表页 JS 渲染），
  盐城接入 `jsychrss.yancheng.gov.cn/col/col3431` 并补登统一招聘公告种子；新增附件按文件头识别格式
  （政务云下载链接扩展名不可靠）、合并单元格向下沿用单位/主管部门、表头去空白与关键词长度择优。

- 2026-12-30　多城市适配：淮安接入「事业单位招聘」聚合页（41 条拟聘入库，岗位表尚未找到）；
  `detect_kind` 支持「选聘」；列表锚文本被截断时用详情页 `<title>` 补判公告类型；
  新增 `looks_like_name_list`，把笔试/面试名单挡在岗位表之外。

- 2026-12-30　招满状态改为**按单位**判定：`query._classify` 用「该单位的拟聘记录 / 公示标题里的单位名」
  判断是否已公示，修掉「同城有公示→全市岗位都算未招满」的问题（南京 2026 的 21 个岗位由「未招满」回到「待公示」）。

- 2026-12-30　前端 `planText`：招聘人数为 0（长期招聘/未公布）的岗位显示「若干」，详情抽屉的缺口与招满率显示 —。

- 2026-12-30　采集入口支持栏目翻页：`registry` 增加 `list_urls` + `page_url_template` + `max_list_pages`，
  `pipeline.collect` 逐页抓取直到 404 / 无新公告；南京候选公告 5→18 条，重采后 2026 年度补到 21 个岗位、95 条拟聘。
- 2026-12-30　修复公告年度误标：标题无年份时改用发布日期定年度（此前「人事考试中心编外招聘」被记成 2027）。
- 2026-12-30　移除全部演示数据（`positions` 396→313，`hires` 124→22，`applications` 83→0，
  `announcements` 13→6），删除 `seed/demo_data.py`，停用自动灌数；前端「数据说明」与静态站采集说明同步改写。

- 2026-12-30　`pipeline._map_columns` 改为按匹配强度打分（完全相同 > 前缀 > 包含；带「成绩/排名/分数」的列降级），
  修掉「招聘单位」被 `现工作单位`、`单位考评成绩` 抢占、单位被解析成 `74.4` 的问题。
- 2026-12-30　新增 `collectors/xls.py`（OLE2 + BIFF8 手写读取），采集支持 `.xls` 附件；
  南京 2026 的 4 份拟聘公示里有 3 份附件是 `.xls`，此前全部解析为 0 条。
- 2026-12-30　定向重采南京 2026 四份公示，`hires` 现有 22 条 live（旧的 3 条错误记录已覆盖）。
