"""Editable local job preferences and conservative matching."""

import json
import re
import unicodedata
from contextlib import closing

from . import storage

DEGREES = {"高中": 1, "中专": 1, "专科": 2, "大专": 2, "本科": 3,
           "硕士": 4, "博士": 5}
DEGREE_PATTERN = "|".join(DEGREES)
LIST_FIELDS = ("locations", "keywords", "organization_types", "excluded")
REGIONS = ("成都", "重庆", "北京", "上海", "广州", "深圳", "杭州", "南京", "武汉", "西安",
           "绵阳", "德阳", "四川")
TYPES = ("事业单位", "高校", "国企", "民企", "科研院所", "医院", "政府机关", "外企")


def normalized(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def keyword(value):
    value = normalized(value)
    return value[:-1] if len(value) > 2 and value.endswith("岗") else value


def terms(value):
    values = re.split(r"(?:[，,、；;\n]|以及|或者|和|或|与)+", value)
    return list(dict.fromkeys(part.strip() for part in values if part.strip()))


def parse(original):
    """Suggest criteria for common Chinese intent phrases."""
    criteria = {key: [] for key in LIST_FIELDS}
    criteria["degree"] = ""
    for clause in re.split(r"[，,。；;\n]", original):
        clause = clause.strip()
        if not clause:
            continue
        excluded = re.search(r"(?:排除|不要|不考虑)\s*(.+)", clause)
        if excluded:
            criteria["excluded"].extend(terms(excluded[1]))
            clause = clause[:excluded.start()].strip()
        types = [kind for kind in TYPES if kind in clause]
        if types:
            criteria["organization_types"].extend(types)
        degree = re.search(rf"({DEGREE_PATTERN})(?:学历|学位|研究生)?\s*(?:可报|毕业|学历|学位|以上|$)", clause)
        if degree:
            criteria["degree"] = degree[1]
        place = re.match(r"^(?:想找|寻找|找|想在|在)?\s*(.+?)(?:市的?|地区的?|的)", clause)
        if place or clause in REGIONS:
            location = place[1] if place else clause
            if location in REGIONS or (place and "市" in clause[:place.end()]):
                criteria["locations"].append(location)
                clause = clause[place.end():].strip() if place else ""
        if clause and not clause.startswith(("优先", "偏好", "尤其")) and not degree:
            for term in terms(clause):
                term = re.sub(r"^(?:想找|寻找|找)\s*", "", term)
                for kind in types:
                    if term.startswith(kind):
                        term = term[len(kind):]
                if any(word in term for word in ("岗", "助理", "教师", "工程师", "研究员", "文员", "销售")):
                    criteria["keywords"].append(term)
    for key in LIST_FIELDS:
        criteria[key] = list(dict.fromkeys(criteria[key]))
    return criteria


def read(database):
    with closing(storage.connect(database)) as connection:
        row = connection.execute("SELECT original, criteria FROM job_profile WHERE id = 1").fetchone()
    if row is None:
        return "", parse("")
    return row["original"], json.loads(row["criteria"])


def save(database, original, form):
    if len(original) > 2000:
        raise ValueError("求职意向最多 2000 字")
    criteria = {key: terms(form.get(key, "")) for key in LIST_FIELDS}
    degree = form.get("degree", "")
    if degree and degree not in DEGREES:
        raise ValueError("请选择有效学历")
    if any(len(values) > 30 or any(len(value) > 100 for value in values)
           for values in criteria.values()):
        raise ValueError("每类条件最多 30 项，每项最多 100 字")
    criteria["degree"] = degree
    with closing(storage.connect(database)) as connection, connection:
        connection.execute(
            """INSERT INTO job_profile (id, original, criteria) VALUES (1, ?, ?)
               ON CONFLICT(id) DO UPDATE SET original=excluded.original, criteria=excluded.criteria""",
            (original, json.dumps(criteria, ensure_ascii=False)),
        )
    return criteria


def match(job, fields, criteria):
    """Return the hard-filter outcome and a preference score."""
    unresolved = []
    title = normalized(job["title"])
    location = normalized(job["location"])
    organization = normalized(job["organization"])
    if not any(criteria.values()):
        return "未设置", 0, []
    if any(normalized(term) in f"{title} {organization}" for term in criteria["excluded"]):
        return "不匹配", 0, ["命中排除词"]
    if criteria["keywords"] and not any(keyword(term) in title for term in criteria["keywords"]):
        return "不匹配", 0, ["岗位关键词不符"]
    if criteria["locations"]:
        if not location or location in {"待核实", "未公布"}:
            unresolved.append("工作地点待核实")
        elif not any(normalized(term) in location for term in criteria["locations"]):
            return "不匹配", 0, ["工作地点不符"]
    if criteria["degree"]:
        requirement = normalized(fields.get("学历", ""))
        levels = re.findall(DEGREE_PATTERN, requirement)
        if requirement in {"不限", "无要求", "学历不限", "无学历要求"}:
            pass
        elif re.fullmatch(rf"({DEGREE_PATTERN})(?:学历|学位|研究生)?(?:及以上|以上|起|或以上)?", requirement):
            if DEGREES[criteria["degree"]] < DEGREES[levels[0]]:
                return "不匹配", 0, ["学历低于要求"]
        else:
            unresolved.append("学历要求待核实")
    organization_type = normalized(fields.get("单位类型", ""))
    preference = sum(normalized(kind) in organization_type for kind in criteria["organization_types"])
    return ("待核实" if unresolved else "匹配"), preference, unresolved
