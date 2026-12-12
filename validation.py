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
                    if len(text) <= 30 and kind_of(text, project.rules) and not any(c.isdigit() for c in text):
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
