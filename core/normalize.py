"""字段归一化：学历层次、应届政策、专业大类、岗位类别、姓名脱敏。

采集器与种子数据共用同一套规则，保证筛选口径一致。
"""
from __future__ import annotations

import re

EDU_ORDER = ["大专及以下", "本科", "硕士研究生", "博士研究生"]

# 专业大类关键词表（按优先级从具体到宽泛匹配）
MAJOR_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("计算机类", ("计算机", "软件工程", "软件技术", "网络工程", "信息安全", "大数据", "人工智能",
                "数据科学", "物联网", "数字媒体技术", "信息管理", "电子信息工程", "通信工程",
                "自动化", "智能科学", "网络空间安全", "计算机科学与技术")),
    ("电子信息类", ("电子信息", "电气工程", "电子科学", "微电子", "光电", "通信", "集成电路")),
    ("财经财会类", ("会计", "财务", "财政", "税务", "审计", "金融", "经济", "统计", "资产评估")),
    ("法律类", ("法学", "法律", "知识产权", "司法", "公安", "侦查")),
    ("医学类", ("临床医学", "护理", "药学", "中医", "口腔", "公共卫生", "医学检验", "影像",
              "麻醉", "康复", "预防医学", "卫生管理", "助产")),
    ("教育类", ("教育学", "学前教育", "小学教育", "学科教学", "体育教育", "特殊教育", "教育技术")),
    ("语言文学类", ("汉语言", "中国语言", "新闻", "传播", "秘书学", "外国语言", "英语", "日语",
                 "翻译", "广告学", "编辑出版")),
    ("土木建筑类", ("土木", "建筑", "城乡规划", "市政", "测绘", "给排水", "工程管理", "工程造价",
                 "水利", "交通工程", "风景园林")),
    ("管理类", ("行政管理", "公共管理", "工商管理", "人力资源管理", "档案学", "图书情报",
              "物流管理", "旅游管理", "市场营销", "管理学", "社会保障")),
    ("农林环境类", ("农学", "林学", "园艺", "植物保护", "动物医学", "环境工程", "环境科学",
                 "生态学", "食品科学", "水产")),
    ("机电机械类", ("机械", "机电", "车辆工程", "材料科学", "能源动力", "工业设计", "焊接")),
]

MAJOR_CATEGORIES = [name for name, _ in MAJOR_RULES] + ["不限专业"]

FRESH_OPTIONS = ["应届限定", "不限应届", "仅社会人员"]
JOB_CATEGORIES = ["管理岗", "专业技术岗", "工勤技能岗"]

_EDU_PATTERNS = [
    ("博士研究生", r"博士"),
    ("硕士研究生", r"硕士|研究生"),
    ("本科", r"本科|学士|大学本科"),
    ("大专及以下", r"大专|专科|高职|中专|高中|中职"),
]


def edu_level(text: str) -> str:
    t = (text or "").replace(" ", "")
    if not t or t in ("不限", "无", "—", "-"):
        return "不限"
    for level, pat in _EDU_PATTERNS:
        if re.search(pat, t):
            return level
    return "不限"


def edu_is_full_time(text: str) -> bool:
    return "全日制" in (text or "")


def fresh_policy(text: str) -> str:
    t = (text or "").replace(" ", "")
    if not t:
        return "不限应届"
    if re.search(r"社会人员|非应届|有.{0,6}工作经历|在职", t):
        return "仅社会人员"
    if re.search(r"应届|毕业生|择业期|当年毕业|高校毕业", t):
        return "不限应届" if re.search(r"不限|均可|应往届", t) else "应届限定"
    return "不限应届"


def major_categories(text: str) -> list[str]:
    """把专业要求原文映射为专业大类列表；无法命中则返回 ['其他专业']。"""
    t = (text or "").replace(" ", "")
    if not t or t in ("不限", "专业不限", "无"):
        return ["不限专业"]
    if "不限" in t and len(t) <= 8:
        return ["不限专业"]
    hits: list[str] = []
    for cat, kws in MAJOR_RULES:
        if any(k in t for k in kws):
            hits.append(cat)
    if not hits:
        hits = ["其他专业"]
    return hits


def job_category(text: str) -> str:
    t = (text or "").replace(" ", "")
    if "工勤" in t or "技能" in t:
        return "工勤技能岗"
    if "管理" in t:
        return "管理岗"
    if "专技" in t or "专业技术" in t or "技术岗" in t:
        return "专业技术岗"
    return "专业技术岗"


def mask_name(name: str) -> str:
    n = (name or "").strip()
    if len(n) <= 1:
        return n or "—"
    if len(n) == 2:
        return n[0] + "*"
    return n[0] + "*" * (len(n) - 2) + n[-1]


def normalize_year(text: str) -> int | None:
    m = re.search(r"(20\d{2})\s*年", text or "")
    return int(m.group(1)) if m else None


def detect_kind(title: str) -> str:
    t = title or ""
    if re.search(r"拟聘用|拟录用|聘用人员名单|录用人员|拟聘人员", t):
        return "hire_notice"
    if re.search(r"报名情况|报名人数|缴费人数|报名统计", t):
        return "apply_stats"
    if re.search(r"招聘|招考|选聘|公开选调|遴选", t):
        return "recruit"
    return "other"


def is_recruitment_title(title: str) -> bool:
    t = title or ""
    return bool(re.search(r"事业单位|公开招聘|公开选聘|招聘公告|招聘简章|拟聘用|拟录用|岗位表|招聘人员|招考", t))
