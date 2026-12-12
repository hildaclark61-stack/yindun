"""Compare output data against the reviewed substitutions before publishing a file."""
from datetime import date, datetime, time
from itertools import zip_longest
from pathlib import Path
import zipfile
import re
from contextlib import closing
from openpyxl import load_workbook
from files import csv_data, kind_of, formula_text, records
from core import COMPANY
import rules as rule_settings
from rules import IDENTIFIER_KINDS


def check_company_residuals(project, target):
    """Independent check of mapped full names; this cannot detect unknown entities."""
    excluded = {old for _, old in project._excluded}
    entries = project.entries()
    names = {old for kind, old, _ in entries if kind == '企业' and COMPANY.fullmatch(old)
             and old not in excluded and old not in project.rules['whitelist']} if '企业' in project.rules['enabled'] else set()
    if not names:
        return {'status': 'not_applicable', 'scope': '仅已映射完整公司名，不代表无其他敏感内容'}
    # Approved display labels and deliberately retained longer values are not leftovers.
    retained = {new for _, _, new in entries} | excluded | set(project.rules['whitelist'])
    pattern = re.compile('|'.join(re.escape(s) for s in sorted(retained | names, key=lambda s: (-len(s), s)) if s))
    with closing(records(target, project.rules)) as stream:
        for _, location, text, _ in stream:
            if any(m.group() in names and m.group() not in retained for m in pattern.finditer(text)):
                raise ValueError('导出复核失败：仍有应替换的完整公司名称残留。位置：' + location)
    return {'status': 'passed', 'names_checked': len(names), 'scope': '仅已映射完整公司名，不代表无其他敏感内容'}


def verify_export(project, source, target):
    result = {'status': 'passed', 'rows': 0, 'cells': 0, 'numeric_cells_preserved': 0,
              'business_checked': dict.fromkeys(rule_settings.BUSINESS, 0),
              'date_cells_preserved': 0, 'formulas_checked': 0, 'scope': '单元格、行列及公式文本；不重新计算公式结果'}
    result['company_residual_check'] = check_company_residuals(project, target)
    suffix = Path(source).suffix.lower()
    if suffix == '.txt':
        expected = project.substitute(Path(source).read_text(encoding='utf-8-sig'))[0]
        if Path(target).read_text(encoding='utf-8-sig') != expected:
            raise ValueError('导出复核失败：文本内容不符合替换规则。')
        return result
    original = output = None
    if suffix == '.xlsx':
        with zipfile.ZipFile(source) as a, zipfile.ZipFile(target) as b:
            if a.namelist() != b.namelist():
                raise ValueError('导出复核失败：Excel 部件清单发生变化。')
            if 'xl/styles.xml' in a.namelist() and a.read('xl/styles.xml') != b.read('xl/styles.xml'):
                raise ValueError('导出复核失败：Excel 样式部件发生变化。')
        original = load_workbook(source, read_only=True, data_only=False)
        output = load_workbook(target, read_only=True, data_only=False)
        if len(original.worksheets) != len(output.worksheets):
            original.close()
            output.close()
            raise ValueError('导出复核失败：工作表数量发生变化。')
        sheet_names = {sheet.title: project.sheet_name(sheet.title) for sheet in original}
        groups = [(left.title, left.iter_rows(), right.iter_rows(), sheet_names[left.title], right.title, left.sheet_state, right.sheet_state)
                  for left, right in zip(original, output)]
    else:
        a, _, _ = csv_data(source)
        b, _, _ = csv_data(target)
        sheet_names = {}
        groups = [('', iter(a), iter(b), '', '', '', '')]
    try:
        for title, before, after, expected_title, actual_title, expected_state, actual_state in groups:
            if expected_title != actual_title or expected_state != actual_state:
                raise ValueError('导出复核失败：工作表名称或隐藏状态不符合预期。')
            headers = {}
            for row_number, pair in enumerate(zip_longest(before, after), 1):
                left, right = pair
                if left is None or right is None or len(left) != len(right):
                    raise ValueError('导出复核失败：行数或列数发生变化。')
                result['rows'] += 1
                for column, (a, b) in enumerate(zip(left, right)):
                    raw = a.value if suffix == '.xlsx' else a
                    actual = b.value if suffix == '.xlsx' else b
                    text = '' if raw is None else str(raw)
                    is_header = len(text) <= 30 and not any(c.isdigit() for c in text) and kind_of(text, project.rules)
                    if is_header:
                        headers[column] = text
                    kind = kind_of(headers.get(column, ''), project.rules)
                    location = f'{title}!行{row_number}列{column + 1}' if title else f'行{row_number}列{column + 1}'
                    if not kind:
                        kind = project.field_kind(source, location, text)
                    expected = raw
                    if suffix == '.xlsx' and a.data_type == 'f':
                        expected = formula_text(project, raw, sheet_names=sheet_names)[0]
                        result['formulas_checked'] += 1
                        if b.data_type != 'f':
                            raise ValueError('导出复核失败：公式被转换成其他类型。')
                    elif kind == '__business__' and (not isinstance(raw, str) or rule_settings.business_value(text)):
                        category = rule_settings.business_group(headers[column])
                        if actual != raw or (suffix == '.xlsx' and raw is not None and (a.data_type != b.data_type or a.number_format != b.number_format)):
                            raise ValueError(f'导出已阻止，{category}与原件不一致：{location}')
                        if not is_header and raw not in (None, ''):
                            result['business_checked'][category] += 1
                        if isinstance(raw, (date, datetime, time)):
                            result['date_cells_preserved'] += 1
                        elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
                            result['numeric_cells_preserved'] += 1
                    elif isinstance(raw, str):
                        expected = project.substitute(raw, number_kind=kind)[0]
                        if suffix == '.xlsx' and b.data_type == 'f':
                            raise ValueError('导出复核失败：普通文本被误转换成公式。')
                    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
                        if kind in IDENTIFIER_KINDS:
                            normalized = str(int(raw)) if float(raw).is_integer() else str(raw)
                            changed = project.substitute(normalized, number_kind=kind)[0]
                            expected = changed if changed != normalized else raw
                        if expected == raw:
                            result['numeric_cells_preserved'] += 1
                    elif isinstance(raw, (date, datetime, time)):
                        result['date_cells_preserved'] += 1
                    if actual != expected:
                        # Do not include financial values or names in a report/error intended for sharing.
                        raise ValueError(f'导出复核失败：工作表序号位置行{row_number}列{column + 1}与预期不符。')
                    result['cells'] += 1
    finally:
        for group in groups:
            for iterator in group[1:3]:
                if hasattr(iterator, 'close'):
                    iterator.close()
        if original:
            original.close()
        if output:
            output.close()
    return result


def workbook_privacy(path):
    from files import xml
    from lxml import etree as ET
    fields = []
    counts = dict.fromkeys(('工作表', '隐藏表', '隐藏行', '隐藏列范围', '批注', '页眉页脚'), 0)
    with zipfile.ZipFile(path) as book:
        for part in book.namelist():
            if not part.endswith('.xml') or not part.startswith(('docProps/', 'xl/workbook.xml', 'xl/worksheets/', 'xl/comments', 'xl/threadedComments/', 'xl/persons/')):
                continue
            for node in xml(book.read(part)).iter():
                if not isinstance(node.tag, str):
                    continue
                key = ET.QName(node).localname
                if key == 'sheet':
                    counts['工作表'] += 1
                    counts['隐藏表'] += int(node.get('state') in ('hidden', 'veryHidden'))
                if key in ('col', 'row') and node.get('hidden') in ('1', 'true'):
                    counts['隐藏行' if key == 'row' else '隐藏列范围'] += 1
                if key in ('comment', 'threadedComment'):
                    counts['批注'] += 1
                if key.endswith(('Header', 'Footer')) and node.text:
                    counts['页眉页脚'] += 1
                if ((key in ('creator', 'lastModifiedBy', 'Company', 'Manager', 'author', 'title', 'subject', 'description', 'keywords') and (node.text or '').strip())
                        or (key == 'property' and part == 'docProps/custom.xml') or key == 'person'):
                    fields.append(part + '/' + key)
    return {'structure': counts, 'attributes': fields}


def privacy_check(project, path, target, pages=0):
    """Read the actual output independently. Do not include matched values in warnings."""
    from collections import Counter
    from core import TAG
    import rules
    findings, counts = [], Counter()
    info = {}
    def flag(kind, location):
        counts[kind] += 1
        if len(findings) < 100:
            findings.append({'type': kind, 'location': location})

    if Path(path).suffix.lower() == '.xlsx':
        info = workbook_privacy(path)
        for key in info['attributes']:
            flag('文件属性或批注作者', key)
    patterns = {'企业': COMPANY, '邮箱': rules.EMAIL, '电话': rules.PHONE, '地址': rules.ADDRESS,
                '长号码': re.compile(r'(?<![a-zA-Z0-9])(?:\d{17}[Xx]|\d{15,30})(?![a-zA-Z0-9])')}
    entries = project.entries()
    labels = sorted({new for _, _, new in entries}, key=len, reverse=True)
    label_pattern = re.compile('|'.join(map(re.escape, labels))) if labels else None
    sensitive = {raw for kind, raw, _ in entries if len(raw) >= 2 and kind != '表名'}
    known = re.compile('|'.join(map(re.escape, sorted(sensitive, key=len, reverse=True)))) if sensitive else None

    checked_tokens = 0
    def inspect(text, location, header=''):
        nonlocal checked_tokens
        if not pages and TAG.search(text):
            project.validate_namespace(text, allow_legacy=True)
            checked_tokens += len(TAG.findall(text))
        if label_pattern:
            text = label_pattern.sub(' ', text)
        if TAG.search(text):
            if not pages:
                raise ValueError('二次检查发现无法匹配的完整代号，已取消导出。位置：' + location)
            flag('OCR 代号需人工核对', location)
        if not text.strip():
            return
        if rules.business_group(header) and not re.search('[一-龥]', text):
            return
        if known and not rules.KEEP_HEADER.search(header) and known.search(text):
            flag('疑似已知原值', location)
        for kind, pattern in patterns.items():
            if pattern.search(text):
                flag(kind, location)
        if not rules.KEEP_HEADER.search(header):
            for kind, label in rules.LABELS.items():
                if (label.search(header) and text.strip() != header.strip()) or re.search('(?:' + label.pattern + r')\s*[:：]\s*\S', text):
                    flag('疑似未处理' + kind, location)

    inspect(Path(target).stem, '导出文件名')
    if pages:
        from visual_files import page_image, recognize
        for index in range(pages):
            with page_image(path, index) as image:
                lines = recognize(image)
            if not lines:
                flag('OCR 无可识别文字', f'第{index+1}页')
            for i, line in enumerate(lines, 1):
                inspect(line['text'], f'第{index+1}页/区域{i}')
            flag('人工核对公章、签字、二维码及遮盖', f'第{index+1}页')
    else:
        for _, location, text, header in records(path, rules.preset('综合财税'), check_precision=False):
            if location.endswith(':富文本'):
                continue  # Cell text was already inspected with its header.
            inspect(text, location, header)
    total = sum(counts.values())
    summary = f'导出校验通过，二次检查有 {total} 条提示，请复核' if total else '导出校验通过，二次检查未发现规则命中，仍需人工复核'
    return {'status': 'review' if total else 'no_hits', 'summary': summary, 'counts': dict(counts),
            'mapped_tokens': checked_tokens, 'total': total, 'first_100': findings, 'workbook': info, 'ocr_pages': pages}
