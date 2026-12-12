"""Validated, portable rule settings. No executable expressions in rule files."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re

KINDS = ('企业', '账号', '证件', '发票', '姓名', '电话', '地址', '案号', '合同号')
NUMBER_KINDS = ('账号', '证件', '发票', '电话')
IDENTIFIER_KINDS = NUMBER_KINDS + ('案号', '合同号')
LABELS = {
    '账号': re.compile(r'银行账号|银行卡号|收款账号|付款账号|对方账号|本方账号|账户号码|账号|帐号|(?:对方|本方|收款|付款)(?:账户|帐户)(?!余额|名称)'),
    '证件': re.compile(r'身份证|证件号|纳税人识别号|税号|统一社会信用代码|社会信用代码'),
    '发票': re.compile(r'发票号码|发票号|发票代码|数电票号|票据号码'),
    '姓名': re.compile(r'姓名|当事人姓名|代理人姓名|联系人姓名|法定代表人'),
    '电话': re.compile(r'手机号|手机号码|联系电话|电话号码|联系电话'),
    '地址': re.compile(r'联系地址|居住地址|户籍地址|注册地址|送达地址|住所地'),
    '案号': re.compile(r'案号|案件编号'),
    '合同号': re.compile(r'合同编号|合同号码|合同号'),
}
COMPANY_HEADER = re.compile(r'公司名称|单位名称|客户名称|供应商名称|购方名称|销方名称|购买方名称|销售方名称|往来单位|对方户名|对方名称|收款人名称|付款人名称|收款单位|付款单位|开户户名|户名')
KEEP_HEADER = re.compile(r'金额|余额|收入|支出|借方|贷方|单价|数量|日期|时间|凭证号|凭证编号|科目')
DEFAULTS_PATH = Path(os.environ.get('LOCALAPPDATA', '.')) / 'LocalRedactor' / 'default-rules.json'


def preset(name='财务'):
    if name not in ('财务', '法律', '自定义'):
        raise ValueError('未知场景模板。')
    return {
        'schema': 2, 'template': name, 'ner_enabled': True,
        'enabled': list(KINDS if name == '法律' else KINDS[:4]),
        'company_mode': 'code' if name == '法律' else 'initials',
        'number_mode': 'code' if name == '法律' else 'partial',
        'long_head': 4, 'long_tail': 4, 'short_width': 8, 'short_head': 2, 'short_tail': 2,
        'headers': {kind: [] for kind in KINDS}, 'terms': [], 'whitelist': [],
    }


def validate(value):
    if isinstance(value, dict) and value.get('schema') == 1:
        value = copy.deepcopy(value)
        value['schema'] = 2
        value['ner_enabled'] = True
    if not isinstance(value, dict) or set(value) != set(preset()):
        raise ValueError('规则文件字段不完整或包含未知字段。')
    value = copy.deepcopy(value)
    if value['schema'] != 2 or value['template'] not in ('财务', '法律', '自定义') or type(value['ner_enabled']) is not bool:
        raise ValueError('规则版本或模板无效。')
    if not isinstance(value['enabled'], list) or any(not isinstance(k, str) or k not in KINDS for k in value['enabled']) or len(set(value['enabled'])) != len(value['enabled']):
        raise ValueError('脱敏类型无效。')
    if value['company_mode'] not in ('initials', 'code') or value['number_mode'] not in ('partial', 'code'):
        raise ValueError('替换方式无效。')
    for key in ('long_head', 'long_tail', 'short_width', 'short_head', 'short_tail'):
        if type(value[key]) is not int or not 0 <= value[key] <= 32:
            raise ValueError('号码位数必须是0到32的整数。')
    if not 2 <= value['short_width'] <= 32 or value['short_head'] + value['short_tail'] >= value['short_width'] or value['long_head'] + value['long_tail'] > value['short_width']:
        raise ValueError('首尾保留位数过多，必须为中间隐藏内容留出位置。')
    if not isinstance(value['headers'], dict) or set(value['headers']) != set(KINDS):
        raise ValueError('表头规则类型不完整。')
    for words in [*value['headers'].values(), value['whitelist']]:
        if not isinstance(words, list) or any(not isinstance(w, str) or not w.strip() or len(w) > 200 for w in words):
            raise ValueError('表头和白名单必须是非空文本列表，每项最多200字。')
    if not isinstance(value['terms'], list):
        raise ValueError('固定词规则必须为列表。')
    for term in value['terms']:
        if not isinstance(term, dict) or set(term) != {'kind', 'text'} or term['kind'] not in KINDS or not isinstance(term['text'], str) or not term['text'].strip() or len(term['text']) > 200:
            raise ValueError('固定词规则格式无效。')
    return value


def load(path):
    return validate(json.loads(Path(path).read_text(encoding='utf-8-sig')))


def save(path, value):
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('规则文件必须保存为 .json，避免覆盖其他资料。')
    value = validate(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def defaults():
    return load(DEFAULTS_PATH) if DEFAULTS_PATH.exists() else preset()


def fingerprint(value):
    return hashlib.sha256(json.dumps(validate(value), ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def labels_for(value):
    return {kind: re.compile('|'.join([label.pattern, *(re.escape(w) for w in value['headers'][kind])]))
            for kind, label in LABELS.items() if kind in value['enabled']}


def company_header_for(value):
    return re.compile('|'.join([COMPANY_HEADER.pattern, *(re.escape(w) for w in value['headers']['企业'])]))


def protected_text(text, value):
    for word in sorted(value['whitelist'], key=len, reverse=True):
        text = text.replace(word, ' ' * len(word))
    return text
