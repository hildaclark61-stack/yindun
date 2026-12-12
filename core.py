"""Local detection, review, trace and reversible Presidio substitutions."""
import hashlib
import json
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from pypinyin import Style, lazy_pinyin
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig, RecognizerResult
import rules as rule_settings
import chinese_ner
import audit
import admin_regions
from functools import lru_cache
from rules import KINDS, NUMBER_KINDS, IDENTIFIER_KINDS

TAG = re.compile(r'〔(?P<kind>企业|账号|证件|发票|表名|姓名|电话|地址|案号|合同号|流水号|邮箱|员工编号|社保号)(?P<id>\d{8})(?:@(?P<project>[a-f0-9]{12}))?〕')
TAG_START = re.compile(r'〔(?:企业|账号|证件|发票|表名|姓名|电话|地址|案号|合同号|流水号|邮箱|员工编号|社保号)(?=\d|@)')
TAG_WITHOUT_OPEN = re.compile(r'(?<!〔)(?:企业|账号|证件|发票|表名|姓名|电话|地址|案号|合同号|流水号|邮箱|员工编号|社保号)\d{8}@[A-Za-z0-9]{1,20}〕')
COMPANY = re.compile(r'[\u4e00-\u9fffA-Za-z0-9（）()·&]{2,70}?(?:股份有限公司|有限责任公司|有限公司|合伙企业|个人独资企业|合作社|事务所)(?:[\u4e00-\u9fff]{0,15}分公司)?')
REGIONS = '黑龙江|内蒙古|河北|河南|山东|山西|陕西|辽宁|吉林|江苏|浙江|安徽|福建|江西|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|甘肃|青海|宁夏|新疆|北京|天津|上海|重庆|香港|澳门|台湾'
SUFFIX = re.compile(r'(股份有限公司|有限责任公司|有限公司|合伙企业|个人独资企业|合作社|事务所)(.*)$')
INDUSTRIES = re.compile(r'(钢结构|信息技术|网络科技|生物科技|科技|技术|贸易|商贸|建筑工程|建筑|工程|咨询|管理|服务|物流|运输|制造|机械|设备|电子|食品|医药|实业|材料)$')
GENERIC_COMPANY_WORDS = {'通用', '银行', '公司', '集团', '企业', '政府', '股份', '有限公司', '有限责任公司', '股份有限公司', '总公司', '分公司', 'xls', 'xlsx', 'csv', 'txt', 'pdf', 'png', 'jpg', 'jpeg'}


def non_company_name(raw):
    if COMPANY.fullmatch(raw):
        return False
    return (raw.casefold() in GENERIC_COMPANY_WORDS or admin_regions.is_region(raw)
            or bool(re.search(r'(?:税务局|税务总局|人民政府|财政局|市场监督管理局|国家统计局)$', raw))
            or bool(re.match(r'(?:回滚规则|填报说明|说明[:：]|注[:：]|合计|小计)', raw))
            or len(raw) > 60 or any(c in raw for c in '\n\r：:；;'))


def number_display(raw, kind, ident, settings=None):
    if not re.fullmatch(r'[A-Za-z0-9]+', raw):
        raise ValueError('号码需为连续数字或英文字母，请检查原值。')
    config = settings or rule_settings.preset()
    padded = raw.zfill(config['short_width'])
    head, tail = (config['short_head'], config['short_tail']) if len(raw) <= config['short_width'] else (config['long_head'], config['long_tail'])
    visible = padded[:head] + '…' + (padded[-tail:] if tail else '')
    return visible + f'〔{kind}{ident:08d}〕'


@lru_cache(maxsize=16384)
def company_parts(name):
    prefix, body = admin_regions.region_prefix(name)
    suffix = SUFFIX.search(body)
    ending = suffix.group() if suffix else ''
    body = body[:suffix.start()] if suffix else body
    industry = INDUSTRIES.search(body)
    return prefix, body[:industry.start()] if industry else body, industry.group() if industry else '', ending


def company_display(name, ident):
    prefix, stem, industry, ending = company_parts(name)
    if not stem:
        return f'〔企业{ident:08d}〕'
    initials = ''.join(lazy_pinyin(stem, style=Style.FIRST_LETTER)).upper()
    initials = re.sub('[^A-Z0-9]', '', initials) or 'QY'
    return f'{prefix}{initials}{industry}{ending}〔企业{ident:08d}〕'


def initials(text):
    return ''.join(lazy_pinyin(text, style=Style.FIRST_LETTER)).upper()


COMPOUND_SURNAMES = set('欧阳 司马 上官 诸葛 夏侯 东方 皇甫 尉迟 公孙 慕容 司徒 司空 令狐 长孙 宇文 轩辕 南宫 独孤 闻人 端木 钟离 西门 东郭 申屠 澹台 百里 左丘 呼延 拓跋 仲孙 南门 万俟'.split())


def person_label(name, mode):
    if mode == 'code' or not re.fullmatch(r'[\u4e00-\u9fff]{2,4}', name):
        return ''
    size = 2 if name[:2] in COMPOUND_SURNAMES else 1
    surname, given = name[:size], name[size:]
    if not 1 <= len(given) <= 2:
        return ''
    if mode == 'review':
        return initials(surname) + given
    if mode == 'partial':
        return surname + initials(given[0]) + given[1:]
    return surname + initials(given)


@lru_cache(maxsize=16384)
def review_company_label(name):
    suffix = SUFFIX.search(name)
    if not suffix or suffix[2]:
        return ''
    region, body = admin_regions.region_prefix(name[:suffix.start()])
    middle = tail = ''
    match = re.search(r'（([^（）]+)）|\(([^()]+)\)', body)
    if match and admin_regions.is_region(match[1] or match[2]):
        mark = match[0][0] + initials(match[1] or match[2]) + match[0][-1]
        if match.end() == len(body):
            body, tail = body[:match.start()], mark
        else:
            industry_text = body[match.end():]
            if not INDUSTRIES.fullmatch(industry_text):
                return ''
            body, middle = body[:match.start()], mark + initials(industry_text)
    elif not INDUSTRIES.search(body):
        for pos in range(3, len(body)-1):
            if INDUSTRIES.search(body[:pos]) and admin_regions.is_region(body[pos:]):
                body, tail = body[:pos], initials(body[pos:])
                break
    industry = None if middle else INDUSTRIES.search(body)
    stem = body[:industry.start()] if industry else body
    if not re.fullmatch(r'[\u4e00-\u9fff]{2,10}', stem) or not (middle or industry):
        return ''
    return initials(region) + stem + (middle or initials(industry[0])) + tail + suffix[1]


def short_display(value):
    def compact(m):
        label = m['kind'] if m.start() == 0 else ''
        return f"{label}#{int(m['id']):03d}"
    return TAG.sub(compact, value)


def unsafe_company_mapping(original, replacement, mode='initials'):
    if mode == 'review' and (label := review_company_label(original)):
        if not non_company_name(original) and replacement.startswith(label) and TAG.fullmatch(replacement[len(label):]):
            return False
    if non_company_name(original):
        return True
    _, stem, _, _ = company_parts(original)
    return bool(COMPANY.fullmatch(original) and len(stem) >= 2 and re.search(r'[\u4e00-\u9fff]', stem) and stem in replacement)


@dataclass
class Candidate:
    kind: str
    original: str
    replacement: str = ''
    approved: bool = False
    reason: str = ''
    canonical: str = ''
    evidence: list = field(default_factory=list)


class Project:
    def __init__(self, path):
        self.path = Path(path)
        self.db = sqlite3.connect(path)
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS entries (
                kind TEXT, original TEXT, replacement TEXT UNIQUE NOT NULL,
                PRIMARY KEY(kind, original));
            CREATE TABLE IF NOT EXISTS evidence (
                batch TEXT, kind TEXT, original TEXT, source TEXT, location TEXT, context TEXT);
            CREATE TABLE IF NOT EXISTS files (
                output_hash TEXT PRIMARY KEY, source TEXT, source_hash TEXT, operation TEXT);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS company_library (term TEXT, canonical TEXT, PRIMARY KEY(term,canonical));
        ''')
        self.db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)', ('project_id', uuid.uuid4().hex))
        self.db.commit()
        self.project_id = self.db.execute("SELECT value FROM settings WHERE key='project_id'").fetchone()[0]
        self.namespace = self.project_id[:12]
        old = self.db.execute("SELECT name FROM sqlite_master WHERE name='companies'").fetchone()
        if old and not self.db.execute('SELECT 1 FROM entries LIMIT 1').fetchone():
            # Preserve old tokens without leaking original names into new output.
            for alias, token in self.db.execute('SELECT alias, token FROM companies'):
                ident = int(re.search(r'\d+', token).group())
                replacement = company_display(alias, ident)
                if self.db.execute('SELECT 1 FROM entries WHERE replacement=?', (replacement,)).fetchone():
                    replacement += f'〔企业{ident + 10000000:08d}〕'
                self.db.execute('INSERT INTO entries VALUES (?,?,?)', ('企业', alias, replacement))
            self.db.commit()
        self.engine = AnonymizerEngine()
        self._patterns = {}
        self._field_kinds = None
        self._excluded = set()
        self.reload_rules()
        audit.initialize(self)

    def reload_rules(self):
        row = self.db.execute("SELECT value FROM settings WHERE key='rules'").fetchone()
        self.rules = rule_settings.validate(json.loads(row[0])) if row else rule_settings.defaults()
        self.labels = rule_settings.labels_for(self.rules)
        self.company_header = rule_settings.company_header_for(self.rules)
        self._patterns.clear()

    def set_rules(self, value):
        value = rule_settings.validate(value)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('rules', json.dumps(value, ensure_ascii=False)))
        self.reload_rules()

    def field_kind(self, source, location, original):
        if self._field_kinds is None:
            self._field_kinds = {(os.path.normcase(str(Path(source).resolve())), location, original): kind for source, location, original, kind in self.db.execute('SELECT source,location,original,kind FROM evidence WHERE context=original ORDER BY rowid')}
        kind = self._field_kinds.get((os.path.normcase(str(Path(source).resolve())), location, original), '')
        return kind if kind in self.rules['enabled'] else ''

    def scope(self, value):
        def token(match):
            if match['project'] and match['project'] != self.namespace:
                raise ValueError('替换值带有其他客户的项目标识。')
            return f'〔{match["kind"]}{match["id"]}@{self.namespace}〕'
        return TAG.sub(token, value)

    def render(self, original, kind, ident):
        value = f'〔{kind}{ident:08d}〕'
        if kind == '企业' and self.rules['company_mode'] == 'initials':
            value = company_display(original, ident)
        elif kind == '企业' and self.rules['company_mode'] == 'review':
            value = review_company_label(original) + value
        elif kind == '姓名':
            value = person_label(original, self.rules['person_mode']) + value
        elif kind in NUMBER_KINDS and self.rules['number_mode'] == 'partial' and re.fullmatch('[A-Za-z0-9]+', original):
            value = number_display(original, kind, ident, self.rules)
        return self.scope(value)

    def sheet_name(self, original, reverse=False, allow_legacy=False):
        if reverse:
            return self.substitute(original, reverse=True, allow_legacy=allow_legacy)[0]
        new = self.substitute(original)[0]
        if len(new) <= 31:
            return new
        row = self.db.execute("SELECT replacement FROM entries WHERE kind='表名' AND original=?", (original,)).fetchone()
        if row:
            return row[0]
        new = self.render(original, '表名', self.next_id('表名'))
        with self.db:
            self.db.execute('INSERT INTO entries VALUES (?,?,?)', ('表名', original, new))
        self._patterns.clear()
        return new

    def validate_namespace(self, text, allow_legacy=False):
        damaged = [m.start() for m in TAG_START.finditer(text) if not TAG.match(text, m.start())]
        damaged.extend(m.start() for m in TAG_WITHOUT_OPEN.finditer(text))
        if damaged:
            raise ValueError('疑似代号缺损或格式被改写，已阻止还原。字符位置：' + '、'.join(str(i + 1) for i in damaged[:20]))
        for match in TAG.finditer(text):
            if match['project'] and match['project'] != self.namespace:
                raise ValueError('代号属于其他客户项目，已阻止还原。')
            if not match['project'] and not allow_legacy:
                raise ValueError('旧版代号没有项目标识，不能安全地猜测归属。请通过原项目记录中的文件还原。')

    def entries(self):
        return list(self.db.execute('SELECT kind, original, replacement FROM entries ORDER BY rowid'))

    def next_id(self, kind):
        ids = [int(m['id']) for _, _, token in self.entries() for m in TAG.finditer(token) if m['kind'] == kind]
        return max(ids, default=0) + 1

    def save_review(self, candidates, batch):
        self._patterns.clear()
        self._field_kinds = None
        with self.db:
            for item in candidates:
                if not item.approved:
                    raise ValueError('仍有未审核项目，请接受、修改或排除后再导出。')
                if not item.replacement:
                    continue  # Explicitly excluded by the reviewer.
                if not item.original or item.original == item.replacement:
                    raise ValueError('原值不能为空或与替换值相同。')
                self.validate_source(item.original, item.evidence)
                old = self.db.execute('SELECT replacement FROM entries WHERE kind=? AND original=?', (item.kind, item.original)).fetchone()
                if not old:
                    item.replacement = self.scope(item.replacement)
                if old and old[0] != item.replacement:
                    raise ValueError('原值已有固定代号，不能改变历史映射。')
                collision = self.db.execute('SELECT kind,original FROM entries WHERE replacement=?', (item.replacement,)).fetchone()
                if collision and collision != (item.kind, item.original):
                    raise ValueError('替换值与其他原值重复，无法准确还原，请调整：' + item.replacement)
                if not old:
                    self.db.execute('INSERT INTO entries VALUES (?,?,?)', (item.kind, item.original, item.replacement))
                if item.kind == '企业' and item.canonical and item.canonical != item.original:
                    owner = self.db.execute("SELECT replacement FROM entries WHERE kind='企业' AND original=?", (item.canonical,)).fetchone()
                    identity = TAG.search(item.replacement)
                    if owner and TAG.search(owner[0])['id'] != identity['id']:
                        raise ValueError('简称与全称的企业编号不一致，请核对对应关系，不能自动合并。')
                    if not owner:
                        self.db.execute('INSERT INTO entries VALUES (?,?,?)', ('企业', item.canonical, self.render(item.canonical,'企业',int(identity['id']))))
                for source, location, context in item.evidence:
                    self.db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?)', (batch, item.kind, item.original, source, location, context))
        self.set_exclusions(candidates)
        audit.review(self, candidates, 'export_review', batch)

    def validate_source(self, original, evidence):
        missing = [(source, location) for source, location, context in evidence if original not in context]
        if not original or missing:
            locations = '；'.join(f'{source} / {location}' for source, location in missing[:5])
            raise ValueError('修改后的原值未出现在全部来源中，请核对名称范围或重新识别。' + locations)

    def validate_restore_mapping(self):
        seen = {}
        for kind, original, replacement in self.entries():
            if not original or not replacement or original == replacement or not TAG.search(replacement):
                raise ValueError('映射库存在不完整记录，已阻止还原。请核对项目映射。')
            if replacement in seen and seen[replacement] != (kind, original):
                raise ValueError('同一完整代号对应多个原值，已阻止还原。')
            self.validate_namespace(replacement, allow_legacy=True)
            seen[replacement] = (kind, original)

    def set_exclusions(self, candidates):
        self._excluded = {(c.kind, c.original) for c in candidates if c.approved and not c.replacement}
        self._patterns.clear()

    def substitute(self, text, reverse=False, number_kind='', allow_legacy=False, record_change=None):
        if not reverse and number_kind == '__business__' and rule_settings.business_value(text):
            return text, 0
        if reverse:
            try:
                self.validate_namespace(text, allow_legacy)
            except ValueError:
                self._record_unresolved(text, record_change)
                raise
        label_kinds = tuple(kind for kind, label in self.labels.items() if label.search(text))
        cache_key = (reverse, number_kind, label_kinds)
        cached = self._patterns.get(cache_key)
        if cached:
            mapping, pattern = cached
        else:
            mapping, pattern = self._make_pattern(reverse, number_kind, label_kinds)
            self._patterns[cache_key] = (mapping, pattern)
        if not mapping:
            if reverse and TAG.search(text):
                self._record_unresolved(text, record_change)
                raise ValueError('当前项目没有这些代号的映射。')
            return text, 0
        searchable = text if reverse else rule_settings.protected_text(text, self.rules)
        excluded = {original for _, original in self._excluded} if not reverse else set()
        matches = [m for m in pattern.finditer(searchable) if m.group() in mapping and m.group() not in excluded]
        if reverse:
            result = pattern.sub(lambda m: mapping[m.group()], text)
            if TAG.search(result):
                self._record_unresolved(text, record_change, matches)
                raise ValueError('有无法完整匹配的代号，请检查客户项目或 AI 是否改写代号。')
            if record_change:
                self._record_changes(text, matches, mapping, record_change)
            return result, len(matches)
        results, operators = [], {}
        for i, match in enumerate(matches):
            entity = f'SENSITIVE_{i}'
            results.append(RecognizerResult(entity, match.start(), match.end(), 1.0))
            operators[entity] = OperatorConfig('replace', {'new_value': mapping[match.group()]})
        if not results:
            return text, 0
        result = self.engine.anonymize(text=text, analyzer_results=results, operators=operators).text
        if record_change:
            self._record_changes(text, matches, mapping, record_change)
        return result, len(matches)

    def _record_changes(self, text, matches, mapping, callback):
        for match in matches:
            old, new = match.group(), mapping[match.group()]
            tag = TAG.search(old) or TAG.search(new)
            callback({'kind': tag['kind'] if tag else '其他', 'before': old, 'after': new,
                      'start': match.start(), 'end': match.end(), 'context': text[max(0, match.start() - 30):match.end() + 30]})

    def _record_unresolved(self, text, callback, matched=()):
        if callback:
            for tag in TAG.finditer(text):
                if any(m.start() <= tag.start() and tag.end() <= m.end() for m in matched):
                    continue
                callback({'kind': tag['kind'], 'before': tag.group(), 'after': '', 'unresolved': True,
                          'start': tag.start(), 'end': tag.end(), 'context': text[max(0, tag.start() - 30):tag.end() + 30]})
            for pattern in (TAG_START, TAG_WITHOUT_OPEN):
                for match in pattern.finditer(text):
                    if pattern is TAG_START and TAG.match(text, match.start()):
                        continue
                    end = match.end()
                    if pattern is TAG_START:
                        close = text.find('〕', end)
                        end = close + 1 if close >= 0 else min(len(text), match.start() + 100)
                    callback({'kind': '代号异常', 'before': text[match.start():end], 'after': '', 'unresolved': True,
                              'start': match.start(), 'end': end, 'context': text[max(0, match.start() - 30):end + 30]})

    def _make_pattern(self, reverse, number_kind, label_kinds):
        pairs = []
        preferred = number_kind or (label_kinds[0] if len(label_kinds) == 1 else '')
        for kind, old, new in self.entries():
            if reverse:
                pairs.append((new, old))
            elif kind == '企业' and kind in self.rules['enabled'] and (kind, old) not in self._excluded and old not in self.rules['whitelist'] and unsafe_company_mapping(old, new, self.rules['company_mode']) and not any(t['kind'] == kind and t['text'] == old for t in self.rules['terms']):
                raise ValueError('既有企业映射包含通用词、地区或未隐藏的完整字号，已阻止继续脱敏。请保留旧项目用于还原，新建项目从原件重新识别。')
            elif preferred in ('__keep__', '__formula__') and kind != '企业' and any(c.isdigit() for c in old):
                continue
            elif kind in ('流水号', '员工编号', '社保号', '合同号') and old.isdecimal() and kind != preferred and kind not in label_kinds:
                continue
            elif preferred in IDENTIFIER_KINDS and kind in IDENTIFIER_KINDS and preferred != kind:
                continue
            elif kind in self.rules['enabled'] and (kind, old) not in self._excluded and old not in self.rules['whitelist'] and (kind not in NUMBER_KINDS or (kind == preferred if preferred else kind in label_kinds or len(old) >= 15 or kind == '电话')):
                pairs.append((old, new))
        if len({old for old, new in pairs}) < len(pairs):
            raise ValueError('同一原值存在多种类型且上下文不明确，请拆分或人工核对该字段。')
        mapping = dict(pairs)
        if not mapping:
            return {}, None
        # Excluding a short alias must not hide an approved longer company name.
        keys = set(mapping) | ({old for _, old in self._excluded if old} if not reverse else set())
        pattern = re.compile('|'.join(
            re.escape(key) if reverse or not re.fullmatch('[A-Za-z0-9]+', key)
            else r'(?<![A-Za-z0-9])' + re.escape(key) + r'(?![A-Za-z0-9])'
            for key in sorted(keys, key=lambda k: (-len(k), k))))
        return mapping, pattern

    def trace(self, query):
        return self.db.execute('''SELECT e.kind,e.original,e.replacement,v.source,v.location,v.context
            FROM entries e LEFT JOIN evidence v ON e.kind=v.kind AND e.original=v.original
            WHERE instr(e.original,?) OR instr(e.replacement,?) ORDER BY e.rowid''', (query, query)).fetchall()


def scan(project, records):
    """Records: (source, location, text, column header). New findings require review."""
    records = [row for row in records if not rule_settings.business_group(row[3]) or not rule_settings.business_value(row[2])]
    candidates = {}
    saved_entries = [(kind, old, new) for kind, old, new in project.entries() if kind in project.rules['enabled'] and old not in project.rules['whitelist']]
    known = {(kind, old): token for kind, old, token in saved_entries}
    known_pattern = re.compile('|'.join(re.escape(old) for _, old, _ in sorted(saved_entries, key=lambda e: len(e[1]), reverse=True))) if saved_entries else None
    known_kinds = {old: kind for kind, old, _ in saved_entries}
    library = {}
    for term, canonical in project.db.execute('SELECT term,canonical FROM company_library'):
        library.setdefault(term, set()).add(canonical)
    library_pattern = re.compile('|'.join((r'(?<![A-Za-z0-9])' if s[0].isascii() and s[0].isalnum() else '') + re.escape(s) + (r'(?![A-Za-z0-9])' if s[-1].isascii() and s[-1].isalnum() else '') for s in sorted(library, key=lambda s: (-len(s), s)))) if library and '企业' in project.rules['enabled'] else None

    def add(kind, raw, record, reason, canonical='', linked=False):
        raw = str(raw).strip()
        if not raw or kind not in project.rules['enabled'] or raw in project.rules['whitelist']:
            return
        if kind == '企业' and non_company_name(raw) and (kind,raw) not in known and not any(t['kind'] == '企业' and t['text'] == raw for t in project.rules['terms']):
            return
        if kind == '企业' and not COMPANY.fullmatch(raw) and not (linked or canonical or raw in library or (kind,raw) in known or any(t['kind']==kind and t['text']==raw for t in project.rules['terms'])):
            return  # Model/header alone cannot establish an unlinked short company name.
        key = (kind, raw)
        item = candidates.setdefault(key, Candidate(kind, raw, reason=reason, canonical=canonical))
        item.evidence.append(tuple(str(v) for v in record[:3]))
        if key in known:
            item.replacement = known[key]
            item.approved = not (kind == '企业' and unsafe_company_mapping(raw, known[key], project.rules['company_mode']))
            item.reason = '复用本项目既有映射；如源资料有变化请复核。' if item.approved else '旧映射可能保留完整字号，需新建项目重新识别；旧库保留用于还原。'
            if kind == '企业' and non_company_name(raw):
                item.reason = '既有映射包含通用词，不能自动复用；请核对并排除误识别项，历史还原映射保留。'

    for record in records:
        source, location, text, header = record
        if TAG.search(text):
            raise ValueError('输入含已有脱敏代号，请使用原始文件。')
        text = rule_settings.protected_text(text, project.rules)
        for match in COMPANY.finditer(text):
            raw = re.sub(r'^.*?(?:收到|支付给|付给|转给|支付|收款单位[:：]?|付款单位[:：]?|销售方[:：]?|购买方[:：]?|对方户名[:：]?)', '', match.group())
            add('企业', raw, record, '自动提取公司全称，请检查名称边界。')
            if ('企业', raw) in candidates and raw == text.strip() and len(company_parts(raw)[1]) >= 2 and not (('企业', raw) in known and unsafe_company_mapping(raw, known[('企业', raw)], project.rules['company_mode'])):
                candidates[('企业', raw)].approved = True
                if ('企业', raw) not in known:
                    candidates[('企业', raw)].reason = '独立字段中的完整公司名，规则自动确认；未经人工逐项核对。'
        if project.company_header.search(header) and text.strip() and not project.company_header.fullmatch(text.strip()) and not COMPANY.fullmatch(text.strip()):
            if not re.fullmatch(r'[\d\W]+', text):
                add('企业', text.strip(), record, '单位名称列中的未确定名称，可能为简称或个人，请审核。')
        for kind, pattern in [('邮箱', rule_settings.EMAIL), ('地址', rule_settings.ADDRESS)]:
            if kind in project.rules['enabled']:
                for match in pattern.finditer(text):
                    add(kind, match.group(), record, '格式匹配，请核对识别范围。')
        for kind, label in project.labels.items():
            if kind == '邮箱':
                if label.search(header) and text.strip() != header.strip() and not label.fullmatch(text.strip()) and not rule_settings.EMAIL.search(text):
                    add(kind, text, record, '邮箱格式不完整，请核对。')
                continue
            if kind == '电话' and rule_settings.PHONE.search(text):
                continue
            if kind in ('流水号', '员工编号', '社保号', '合同号'):
                if label.search(header) and text.strip() != header.strip() and not label.fullmatch(text.strip()) and not rule_settings.KEEP_HEADER.search(header):
                    add(kind, text, record, '按编号列识别，请核对完整编号。')
                for match in re.finditer('(?:' + label.pattern + r')\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9_./-]*)', text):
                    add(kind, match[1], record, '按编号标签识别，请审核。')
                continue
            if kind not in NUMBER_KINDS:
                if label.search(header) and text.strip() and text.strip() != header.strip() and not label.fullmatch(text.strip()):
                    add(kind, text.strip(), record, '由明确表头识别，请确认取值范围。')
                for match in re.finditer('(?:' + label.pattern + r')\s*[:：]\s*([^，,；;\n]{1,100})', text):
                    add(kind, match.group(1), record, '由标签提取，请检查内容边界。')
                continue
            if label.search(header) and len(text) <= 80:
                for match in re.finditer(r'(?<![A-Za-z0-9])[A-Za-z0-9]{1,32}(?![A-Za-z0-9])', text):
                    add(kind, match.group(), record, '由列标题识别，请核对类型及原始精度。')
                    if (kind, match.group()) in candidates and re.fullmatch(r'[A-Za-z0-9]{1,32}', text.strip()) and sum(bool(p.search(header)) for p in project.labels.values()) == 1:
                        candidates[(kind, match.group())].approved = True
            for match in re.finditer('(?:' + label.pattern + r')\s*[:：]?\s*([A-Za-z0-9]{1,32})(?![A-Za-z0-9])', text):
                add(kind, match.group(1), record, '由号码前的标签识别。')
        for match in re.finditer(r'(?<![A-Za-z0-9])(?:\d{17}[Xx]|\d{15,30})(?![A-Za-z0-9])', text):
            if not rule_settings.KEEP_HEADER.search(header) and not any(kind in IDENTIFIER_KINDS and label.search(header) for kind,label in project.labels.items()) and not any((kind, match.group()) in candidates for kind in IDENTIFIER_KINDS):
                add('账号', match.group(), record, '无明确标签的长号码，类型需人工确认。')
        if '电话' in project.rules['enabled'] and not rule_settings.KEEP_HEADER.search(header):
            for match in rule_settings.PHONE.finditer(text):
                if any(k != '电话' and k in IDENTIFIER_KINDS and pat.search(header) for k, pat in project.labels.items()):
                    continue
                if any((k, match[0]) in candidates for k in IDENTIFIER_KINDS if k != '电话') and not project.labels['电话'].search(header):
                    continue
                add('电话', match.group(), record, '疑似联系电话，请审核。')
        for term in project.rules['terms']:
            if term['text'] in text:
                add(term['kind'], term['text'], record, '自定义固定词规则。')
        if known_pattern:
            for match in known_pattern.finditer(text):
                add(known_kinds[match.group()], match.group(), record, '复用历史审核映射。')
        if library_pattern:
            for match in library_pattern.finditer(text):
                raw = match.group()
                owners = library[raw]
                if raw not in owners and any(m.start() <= match.start() and match.end() <= m.end() for m in COMPANY.finditer(text)):
                    continue  # A listed alias inside a different complete company name is not a separate entity.
                canonical = next(iter(owners)) if len(owners) == 1 else ''
                add('企业', raw, record, '企业名录匹配，请审核对应：' + ' / '.join(sorted(owners)), canonical=canonical)
                item = candidates.get(('企业', raw))
                if item and len(owners) > 1:
                    item.canonical, item.approved = '', False
                    item.reason = '名录中同一识别词对应多家，不能自动合并：' + ' / '.join(sorted(owners))
                if item and ('企业', raw) not in known:
                    item.canonical = canonical
                    item.reason = '企业名录匹配，请审核对应：' + ' / '.join(sorted(owners))
                    if len(owners) > 1 or raw != canonical:
                        item.approved = False
    if project.rules['ner_enabled'] and set(project.rules['enabled']) & {'企业', '姓名', '地址'}:
        protected = {record[2]: rule_settings.protected_text(record[2], project.rules) for record in records}
        findings = chinese_ner.entities(protected.values())
        for record in records:
            text = protected[record[2]]
            spans = findings.get(text, [])
            # A province/city directly before an ORG may be emitted as a separate GPE.
            organization_spans = []
            for start, end, label in spans:
                if label != 'ORG':
                    continue
                for left, right, previous_label in spans:
                    if previous_label == 'GPE' and right == start and (re.fullmatch(rf'(?:{REGIONS})(?:省|市|自治区|特别行政区)?', text[left:right]) or text[left:right].endswith(('市', '县', '区'))):
                        start = left
                        break
                organization_spans.append((start, end))
            for start, end, label in spans:
                kind = chinese_ner.LABEL_KINDS[label]
                if kind not in project.rules['enabled']:
                    continue
                if label == 'ORG':
                    start, end = next(((a, b) for a, b in organization_spans if b == end and a <= start), (start, end))
                raw = text[start:end].strip()
                if len(raw) < 2:
                    continue
                if rule_settings.KEEP_HEADER.fullmatch(raw):
                    continue
                if kind != '企业' and any(a <= start and end <= b for a, b in organization_spans):
                    continue
                if kind != '企业':
                    inside_company = False
                    for c in candidates.values():
                        if c.kind != '企业' or not (c.approved or re.match(rf'^(?:{REGIONS})', c.original)):
                            continue
                        for match in re.finditer(re.escape(c.original), text):
                            if match.start() <= start and end <= match.end():
                                inside_company = True
                    if inside_company:
                        continue
                # Preserve full company/address candidates instead of adding nested fragments.
                covered = any(c.kind == kind and c.original != raw and raw in c.original and c.original in text for c in candidates.values())
                if covered:
                    # Suggest a narrower boundary only for unconfirmed, overcaptured full names.
                    broad = [key for key, c in candidates.items() if kind == '企业' and COMPANY.fullmatch(raw) and c.kind == kind and c.original != raw and c.original.endswith(raw) and not c.approved and c.reason.startswith('自动提取公司全称')]
                    if not broad:
                        continue
                    evidence = []
                    for key in broad:
                        evidence.extend(candidates.pop(key).evidence)
                    add(kind, raw, record, '中文模型建议缩小公司名边界，请审核。')
                    candidates[(kind, raw)].evidence.extend(evidence)
                else:
                    reason = '中文模型发现，需审核；不据此自动确认身份。' if kind != '地址' else '中文模型发现地点片段，可能不是完整地址，请审核街道及门牌范围。'
                    add(kind, raw, record, reason)
    companies = [c.original for c in candidates.values() if c.kind == '企业' and not (c.original in library and c.original not in library[c.original])]
    alias_owners = {}
    for name in companies:
        prefix, stem, industry, ending = company_parts(name)
        for alias in {stem, stem + industry, prefix + stem + industry}:
            if len(alias) < 2 or alias == name or non_company_name(alias):
                continue
            alias_owners.setdefault(alias, []).append(name)
    if alias_owners:
        alias_pattern = re.compile('|'.join(re.escape(a) for a in sorted(alias_owners, key=len, reverse=True)))
        for record in records:
            remaining = COMPANY.sub('', rule_settings.protected_text(record[2], project.rules))
            for match in alias_pattern.finditer(remaining):
                owners = alias_owners[match.group()]
                canonical = owners[0] if len(owners) == 1 else ''
                add('企业', match.group(), record, '疑似简称，请确认对应：' + ' / '.join(owners), canonical=canonical, linked=True)
    for item in candidates.values():
        if item.kind == '企业' and COMPANY.fullmatch(item.original) and not company_parts(item.original)[1]:
            item.approved = False
            item.reason = '公司名缺少可区分的字号，疑似识别残缺；请核对原文或补充完整名称，不能自动补全。'
        owners = library.get(item.original, set()) if item.kind == '企业' else set()
        if len(owners) > 1:
            item.canonical, item.approved = '', False
            item.reason = '名录中同一识别词对应多家，不能自动合并：' + ' / '.join(sorted(owners))
    counters = {kind: project.next_id(kind) for kind in KINDS}
    identities = {}
    rendered_values = set(known.values())
    for item in candidates.values():
        if item.replacement:
            continue
        identity = (item.kind, item.canonical or item.original)
        if identity not in identities:
            historical = known.get(identity)
            if historical and (match := TAG.search(historical)):
                identities[identity] = int(re.search(r'\d+', match.group()).group())
            else:
                identities[identity] = counters[item.kind]
                counters[item.kind] += 1
        ident = identities[identity]
        item.replacement = project.render(item.original, item.kind, ident)
        if item.kind == '企业' and project.rules['company_mode'] == 'review' and review_company_label(item.original):
            item.approved = False
            item.reason += ' 核对优先会保留字号，请确认拆分和保留范围。'
        if item.canonical and item.canonical != item.original and (item.replacement in rendered_values or item.replacement == project.render(item.canonical, item.kind, ident)):
            # Preserve a distinct complete display value for exact alias restoration.
            suffix = hashlib.sha256(item.original.encode('utf-8')).hexdigest()[:8]
            item.replacement = item.replacement.replace('〔', '-' + suffix + '〔', 1)
        rendered_values.add(item.replacement)
    return list(candidates.values())


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()
