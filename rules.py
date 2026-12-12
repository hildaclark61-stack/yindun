"""Validated, portable rule settings. No executable expressions in rule files."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re

KINDS = ('企业', '账号', '证件', '发票', '姓名', '电话', '地址', '案号', '合同号', '流水号', '邮箱', '员工编号', '社保号')
NUMBER_KINDS = ('账号', '证件', '发票', '电话')
IDENTIFIER_KINDS = NUMBER_KINDS + ('案号', '合同号', '流水号', '员工编号', '社保号')
LABELS = {
    '账号': re.compile(r'银行账号|银行卡号|收款账号|付款账号|对方账号|本方账号|账户号码|账号|帐号|(?:对方|本方|收款|付款)(?:账户|帐户)(?!余额|名称)'),
    '证件': re.compile(r'身份证|证件号|纳税人识别号|税号|统一社会信用代码|社会信用代码'),
    '发票': re.compile(r'发票号码|发票号|发票代码|数电票号|票据号码'),
    '姓名': re.compile(r'姓名|当事人姓名|代理人姓名|联系人姓名|法定代表人|经办人|办税人员|编制人|员工姓名|负责人'),
    '电话': re.compile(r'手机号|手机号码|联系电话|电话号码|固定电话|座机'),
    '流水号': re.compile(r'交易流水号|银行流水号|流水号|交易序号|银行回单编号|回单号|回单编号'),
    '邮箱': re.compile(r'电子邮箱|邮箱|电子邮件|(?i:e-?mail)'),
    '员工编号': re.compile(r'员工编号|员工工号|职工编号|工号'),
    '社保号': re.compile(r'社保编号|社保号|社会保障号码|公积金账号|公积金编号'),
    '地址': re.compile(r'详细地址|经营地址|家庭地址|通讯地址|收货地址|办公地址|联系地址|居住地址|户籍地址|注册地址|送达地址|住所地'),
    '案号': re.compile(r'案号|案件编号'),
    '合同号': re.compile(r'合同编号|合同号码|合同号'),
}
COMPANY_HEADER = re.compile(r'公司名称|单位名称|客户名称|供应商名称|购方名称|销方名称|购买方名称|销售方名称|往来单位|对方户名|对方名称|收款人名称|付款人名称|收款单位|付款单位|开户户名|户名')
KEEP_HEADER = re.compile(r'金额|余额|收入|支出|借方|贷方|单价|数量|日期|时间|凭证号|凭证编号|科目|应发工资|实发工资|基本工资|工资总额|应发合计|实发合计|应纳税额|应纳税所得额|扣缴税额|税额|合计金额')
BUSINESS = {
    '比例及税率': re.compile(r'税率|征收率|利率|费率|比例|占比|百分比|折扣率|增长率|毛利率|利润率|汇率'),
    '日期及期间': re.compile(r'日期|时间|会计期间|所属期|会计年度|会计月份|年月|账期|起止日|记账日|交易日|开票日|到期日|^期间$'),
    '数量': re.compile(r'数量|重量|面积|件数|吨数|工时|天数|人数|体积|单耗'),
    '金额': re.compile(r'金额|余额|单价|总价|价税合计|发生额|收入|支出|借方|贷方|成本|费用|利润|工资|薪金|薪酬|奖金|津贴|补贴|赔偿|补偿金|违约金|合同价|税额|所得额|税款|缴费基数|应发|实发|实付|实收|应收款|应付款|本金|利息|款项|销售额|货款|价款|净额|合计|小计|总计|社保费|公积金缴存|公积金个人|社保个人|养老保险|医疗保险|失业保险|个人所得税|^(?:社保|公积金|社会保险费|住房公积金|个税|借|贷)(?:[（(].*[）)])?$'),
}
INLINE_VALUE = re.compile(r'(?:金额|余额|单价|数量|重量|面积|税额|税率|利率|比例|工资|奖金|赔偿款|赔偿金|合同价款|日期|时间|会计期间|价税合计|应付款|应收款)[ \t]*[:：为]?[ \t]*(?:人民币)?[￥¥$]?[+-]?\d[\d,./年月日:：\-]*(?:%|％|元)?')


def business_value(text):
    # Descriptions such as 工资 can occur in a summary column before company names.
    return bool(business_group(text) or re.fullmatch(
        r'[\d\s,，.。:：/年月日时分秒季度第期元万亿元人民币整角分负零壹贰叁肆伍陆柒捌玖拾佰仟一二三四五六七八九十百千￥¥$%％()（）+—\-]*', text))


def business_group(header):
    name = re.sub(r'\s+', '', str(header))
    if re.search(r'收到|支付给|转给|付给|收取|已付|已收|代付|退回|[:：，,。；;]|[=]|有限公司', name.strip('：:')):
        return ''
    if re.search(r'(?:金额|余额|税额|单价|价税合计|总价|赔偿金|赔偿款|补偿金)(?:[（(].*[）)])?[:：]?$', name):
        return '金额'
    if not name or len(name) > 30 or re.search(r'公司|账号|帐号|卡号|编号|流水号|姓名|名称|户名|人员|地址|电话|邮箱|科目|摘要|说明|类别|类型|方式|备注|证件|身份证|社保号|收款人|付款人', name):
        return ''
    if re.search(r'缴费单位|单位|对方|账户|开户行|发票号|纳税人|代扣人|统一社会信用代码|合同号|工号|银行行号', name):
        return ''
    return next((key for key, pattern in BUSINESS.items() if pattern.search(name)), '')


DEFAULTS_PATH = Path(os.environ.get('LOCALAPPDATA', '.')) / 'LocalRedactor' / 'default-rules.json'


SCENES = {
    '银行流水': ('银行流水|银行存款日记账|流水号|对方账号|对方户名|银行回单', '企业 姓名 账号 流水号 证件 电话'),
    '进销项发票': ('进项发票|销项发票|进销项|发票号码|发票代码|购买方名称|销售方名称', '企业 账号 证件 发票 姓名 电话 地址 邮箱'),
    '凭证及明细账': ('明细账|明细帐|记账凭证|凭证号|凭证编号|辅助核算', '企业 账号 证件 发票 姓名 流水号 合同号'),
    '工资及个税': ('工资表|工资明细|应发工资|实发工资|个税|员工编号|公积金账号', '企业 姓名 证件 账号 电话 地址 邮箱 员工编号 社保号'),
    '财务报表': ('资产负债表|利润表|现金流量表|财务报表', '企业 姓名 证件 电话 邮箱 地址'),
    '税务申报': ('纳税申报|申报表|税务申报|办税人员', '企业 姓名 证件 账号 电话 邮箱 地址'),
    '合同审查': ('合同号|合同编号|合同审查|购销合同|甲方|乙方', '企业 姓名 证件 账号 电话 邮箱 地址 合同号'),
    '综合财税': ('', ' '.join(k for k in KINDS if k != '案号')),
}
OCCUPATIONS = {
    '财税': ('综合财税', '银行流水', '进销项发票', '凭证及明细账', '工资及个税', '财务报表', '税务申报', '财务'),
    '审计': ('财务审计', '专项审计', '往来函证', '关联方核查'),
    '法律': ('合同审查', '民事诉讼', '刑事诉讼', '劳动仲裁', '婚姻家事', '尽职调查', '法律'),
    '人力资源': ('员工档案', '工资薪酬', '社保公积金', '劳动合同'),
    '通用': ('日常文档', '个人隐私', '综合脱敏'),
    '自定义': ('自定义',),
}
EXTRA_SCENES = {
    '财务审计': SCENES['综合财税'][1],
    '专项审计': '企业 姓名 账号 证件 发票 合同号 流水号 电话 地址 邮箱',
    '往来函证': '企业 姓名 账号 证件 电话 地址 邮箱 合同号',
    '关联方核查': '企业 姓名 账号 证件 地址 电话 邮箱 流水号 合同号',
    '民事诉讼': '企业 姓名 证件 账号 电话 地址 邮箱 案号 合同号',
    '刑事诉讼': '企业 姓名 证件 账号 电话 地址 邮箱 案号 流水号',
    '劳动仲裁': '企业 姓名 证件 账号 电话 地址 邮箱 案号 合同号 员工编号 社保号',
    '婚姻家事': '姓名 证件 账号 电话 地址 邮箱 案号 企业',
    '尽职调查': ' '.join(KINDS),
    '员工档案': '姓名 证件 账号 电话 地址 邮箱 员工编号 社保号',
    '工资薪酬': SCENES['工资及个税'][1],
    '社保公积金': '企业 姓名 证件 账号 电话 员工编号 社保号',
    '劳动合同': '企业 姓名 证件 账号 电话 地址 邮箱 合同号 员工编号',
    '日常文档': '企业 姓名 电话 地址 邮箱 证件 账号',
    '个人隐私': '姓名 证件 账号 电话 地址 邮箱 社保号',
    '综合脱敏': ' '.join(KINDS),
}
TEMPLATES = tuple(scene for scenes in OCCUPATIONS.values() for scene in scenes)
MODES = ('company_mode', 'person_mode', 'number_mode')
STRENGTHS = {'核对优先': ('review', 'partial', 'partial'), '常规脱敏': ('initials', 'initials', 'partial'), '加强脱敏': ('code', 'code', 'code')}


def occupation(scene):
    return next(job for job, scenes in OCCUPATIONS.items() if scene in scenes)


def strength(config):
    modes = tuple(config[k] for k in MODES)
    return next((name for name, values in STRENGTHS.items() if values == modes), '单项设置')


def switch(config, scene, level):
    updated = copy.deepcopy(config)
    if scene != config['template']:
        updated['template'] = scene
        if scene != '自定义':
            updated['enabled'] = preset(scene)['enabled']
    if level in STRENGTHS:
        updated.update(zip(MODES, STRENGTHS[level]))
    return validate(updated)

PHONE = re.compile(r'(?<!\d)(?:1[3-9]\d{9}|0\d{2,3}[-－ ]\d{7,8}(?:转\d+)?)(?!\d)')
EMAIL = re.compile(r'[a-zA-Z0-9_%+.-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')
ADDRESS = re.compile(r'[\u4e00-\u9fff]{2,10}(?:省|市|区|县)[\u4e00-\u9fff0-9]{1,24}(?:路|街|巷|道|村|小区)\d{1,6}号(?:[\dA-Za-z-]+(?:楼|栋|单元|室))*')


def suggest_scene(path, rows):
    sample = [Path(path).stem]
    for _, _, text, header in rows[:300]:
        sample.extend((text[:300], header))
    content = '\n'.join(sample)
    hits = [name for name, (pattern, _) in SCENES.items() if pattern and re.search(pattern, content)]
    return hits[0] if len(hits) == 1 else '综合财税'


def preset(name='财务'):
    if name not in TEMPLATES:
        raise ValueError('未知场景模板。')
    if name in SCENES:
        enabled = SCENES[name][1].split()
    elif name in EXTRA_SCENES:
        enabled = EXTRA_SCENES[name].split()
    else:
        enabled = list(KINDS if name == '法律' else KINDS[:4])
    strong = occupation(name) == '法律'
    return {
        'schema': 2, 'template': name, 'ner_enabled': True,
        'enabled': enabled,
        'person_mode': 'code' if strong or name in ('财务', '自定义') else 'initials',
        'company_mode': 'code' if strong else 'initials',
        'number_mode': 'code' if strong else 'partial',
        'long_head': 4, 'long_tail': 4, 'short_width': 8, 'short_head': 2, 'short_tail': 2,
        'headers': {kind: [] for kind in KINDS}, 'terms': [], 'whitelist': [],
    }


def validate(value):
    if isinstance(value, dict) and value.get('schema') == 1:
        value = copy.deepcopy(value)
        value['schema'] = 2
        value['ner_enabled'] = True
    if isinstance(value, dict) and value.get('schema') == 2 and 'person_mode' not in value:
        value = dict(value, person_mode='code')
    if not isinstance(value, dict) or set(value) != set(preset()):
        raise ValueError('规则文件字段不完整或包含未知字段。')
    value = copy.deepcopy(value)
    if value['schema'] != 2 or value['template'] not in TEMPLATES or type(value['ner_enabled']) is not bool:
        raise ValueError('规则版本或模板无效。')
    if not isinstance(value['enabled'], list) or any(not isinstance(k, str) or k not in KINDS for k in value['enabled']) or len(set(value['enabled'])) != len(value['enabled']):
        raise ValueError('脱敏类型无效。')
    if value['company_mode'] not in ('initials', 'review', 'code') or value['person_mode'] not in ('review', 'partial', 'initials', 'code') or value['number_mode'] not in ('partial', 'code'):
        raise ValueError('替换方式无效。')
    for key in ('long_head', 'long_tail', 'short_width', 'short_head', 'short_tail'):
        if type(value[key]) is not int or not 0 <= value[key] <= 32:
            raise ValueError('号码位数必须是0到32的整数。')
    if not 2 <= value['short_width'] <= 32 or value['short_head'] + value['short_tail'] >= value['short_width'] or value['long_head'] + value['long_tail'] > value['short_width']:
        raise ValueError('首尾保留位数过多，必须为中间隐藏内容留出位置。')
    if isinstance(value['headers'], dict) and set(value['headers']) == set(KINDS[:9]):
        value['headers'].update({kind: [] for kind in KINDS[9:]})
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
    labels = {}
    for kind, label in LABELS.items():
        if kind in value['enabled']:
            pattern = label.pattern
            if kind == '账号' and '社保号' in value['enabled']:
                pattern = pattern.replace('|账号|', '|(?<!公积金)账号|')
            labels[kind] = re.compile('|'.join([pattern, *(re.escape(w) for w in value['headers'][kind])]))
    return labels


def company_header_for(value):
    return re.compile('|'.join([COMPANY_HEADER.pattern, *(re.escape(w) for w in value['headers']['企业'])]))


def protected_text(text, value):
    text = INLINE_VALUE.sub(lambda m: ' ' * len(m[0]), text)
    for word in sorted(value['whitelist'], key=len, reverse=True):
        text = text.replace(word, ' ' * len(word))
    return text
