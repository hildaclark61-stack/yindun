"""Restoration checks separate token correctness from original-document differences."""
from itertools import zip_longest
import hashlib
import os
from pathlib import Path
from datetime import date, datetime, time
import zipfile
from openpyxl import load_workbook
from core import TAG, digest
from audit import Operation, text_hash


def reference_info(project, source, selected=None):
    source = Path(source)
    input_hash = digest(source)
    legacy_row = project.db.execute("SELECT source,source_hash FROM files WHERE output_hash=? AND operation='mask'", (input_hash,)).fetchone()
    matches = project.db.execute("SELECT id,source,source_hash,target FROM operations WHERE target_hash=? AND action='mask_file' AND status='succeeded' ORDER BY started DESC", (input_hash,)).fetchall()
    row, binding, ambiguous, legacy = None, '', False, False
    if source.suffix.lower() == '.xlsx':
        with zipfile.ZipFile(source) as archive:
            marker = archive.comment.decode('ascii', errors='replace').split(':')
        if marker[0] == 'LocalRedactor':
            if len(marker) < 2 or marker[1] != project.project_id:
                raise ValueError('文件属于其他客户项目，已阻止还原。')
            if len(marker) >= 3:
                found = project.db.execute("SELECT source,source_hash FROM operations WHERE id=? AND action='mask_file' AND status='succeeded'", (marker[2],)).fetchone()
                if found:
                    row, binding = found, '保留了本项目文件标识（不是防篡改签名）'
    if not row and matches:
        same_path = [m for m in matches if os.path.normcase(str(Path(m[3]).resolve())) == os.path.normcase(str(source.resolve()))]
        eligible = same_path or matches
        if len({m[2] for m in eligible}) == 1:
            row, binding = (eligible[0][1], eligible[0][2]), '输出路径/哈希与操作历史关联' if same_path else '哈希对应唯一原件版本'
        else:
            ambiguous, binding = True, '同一脱敏哈希对应多个原件版本，未自动选择'
    if not row and not ambiguous and legacy_row:
        row, binding, legacy = legacy_row, '旧版文件索引关联，原始来源标识不完整', True
    expected_hash = row[1] if row else ''
    path = Path(selected).resolve() if selected else (Path(row[0]) if row else None)
    result = {'path': str(path) if path else '', 'expected_hash': expected_hash,
              'binding': binding or ('人工指定对照文件，来源关联未自动证明' if selected else '未关联原件'),
              'trusted_original': bool(row) and not legacy, 'selected_manually': bool(selected), 'available': False,
              'ambiguous': ambiguous, 'legacy_index': legacy,
              'candidate_original_hashes': sorted({m[2] for m in matches}),
              'input_matches_record': bool(matches or legacy_row), 'allow_legacy': bool(matches or legacy_row or row)}
    if path and path.is_file():
        if path.suffix.lower() != source.suffix.lower():
            raise ValueError('比对原件与待还原文件的格式必须一致。')
        result['hash'] = digest(path)
        result['available'] = True
        result['hash_matches_record'] = bool((expected_hash and result['hash'] == expected_hash) or (ambiguous and selected and result['hash'] in result['candidate_original_hashes']))
    else:
        result['hash'] = ''
        result['hash_matches_record'] = False
    result['exact_copy_allowed'] = result['input_matches_record'] and result['available'] and result['hash_matches_record']
    return result


def table_pairs(left, right):
    """Yield logical fields without retaining two complete XLSX workbooks in memory."""
    from files import csv_data
    suffix = Path(left).suffix.lower()
    if suffix == '.txt':
        yield '文本内容', Path(left).read_text(encoding='utf-8-sig'), Path(right).read_text(encoding='utf-8-sig'), 's', 's', 'text'
        return
    books, iterators = [], []
    try:
        if suffix == '.csv':
            a, b = csv_data(left)[0], csv_data(right)[0]
            yield 'CSV行数', len(a), len(b), '', '', 'structure'
            groups = [('', iter(a), iter(b))]
        else:
            a = load_workbook(left, read_only=True, data_only=False)
            books.append(a)
            b = load_workbook(right, read_only=True, data_only=False)
            books.append(b)
            yield '工作表数量', len(a.worksheets), len(b.worksheets), '', '', 'structure'
            groups = []
            for i, (first, second) in enumerate(zip_longest(a, b), 1):
                if first is None or second is None:
                    yield f'工作表{i}', first.title if first else None, second.title if second else None, '', '', 'structure'
                    continue
                prefix = f'工作表{i}'
                for label, old, new in [('名称', first.title, second.title), ('显示状态', first.sheet_state, second.sheet_state), ('行数', first.max_row, second.max_row), ('列数', first.max_column, second.max_column)]:
                    yield prefix + ':' + label, old, new, '', '', 'structure'
                groups.append((prefix + ':' + first.title, first.iter_rows(), second.iter_rows()))
        for title, before, after in groups:
            iterators.extend([before, after])
            for row_number, (row_a, row_b) in enumerate(zip_longest(before, after), 1):
                if suffix == '.csv':
                    yield f'行{row_number}:列数', len(row_a or ()), len(row_b or ()), '', '', 'structure'
                for col, (cell_a, cell_b) in enumerate(zip_longest(row_a or (), row_b or ()), 1):
                    if suffix == '.xlsx':
                        old = cell_a.value if cell_a is not None else None
                        new = cell_b.value if cell_b is not None else None
                        old_type = cell_a.data_type if cell_a is not None else ''
                        new_type = cell_b.data_type if cell_b is not None else ''
                    else:
                        old, new, old_type, new_type = cell_a, cell_b, 's', 's'
                    yield f'{title}!行{row_number}列{col}', old, new, old_type, new_type, 'cell'
    finally:
        for iterator in iterators:
            if hasattr(iterator, 'close'):
                iterator.close()
        for book in books:
            book.close()


def verify_tokens(project, source, target, allow_legacy=False):
    from files import formula_text, xml, Q
    sheet_names = {}
    if Path(source).suffix.lower() == '.xlsx':
        with zipfile.ZipFile(source) as archive:
            workbook = xml(archive.read('xl/workbook.xml'))
            source_parts = archive.namelist()
        with zipfile.ZipFile(target) as archive:
            if source_parts != archive.namelist():
                raise ValueError('还原核对失败：Excel 部件清单发生变化。')
            for part in archive.namelist():
                if part.endswith(('.xml', '.rels')):
                    root = xml(archive.read(part))
                    from urllib.parse import unquote
                    if any(TAG.search(node.text or '') or any(TAG.search(unquote(v)) for v in node.attrib.values()) for node in root.iter()):
                        raise ValueError('还原后仍有未恢复的代号：' + part)
        sheet_names = {node.get('name'): project.sheet_name(node.get('name'), True, allow_legacy) for node in workbook.findall('.//' + Q + 'sheet')}
    checked = 0
    pairs = table_pairs(source, target)
    try:
        for location, old, new, old_type, new_type, category in pairs:
            expected = old
            if category == 'structure' and location.endswith(':名称'):
                expected = sheet_names.get(old, old)
            elif isinstance(old, str):
                expected = formula_text(project, old, True, sheet_names, allow_legacy)[0] if old_type == 'f' else project.substitute(old, reverse=True, allow_legacy=allow_legacy)[0]
            if expected != new or (old_type == 'f' and new_type != 'f'):
                raise ValueError('还原核对失败，已阻止输出：' + location)
            checked += 1
    finally:
        pairs.close()
    return {'status': 'passed', 'fields_checked': checked,
            'scope': '已按映射核对代号恢复，并核对输入文件中其他单元格、行列及公式文本保持；未重新计算公式结果'}


def compare_reference(project, output, reference, operation):
    if not reference['available']:
        return {'status': 'no_reference', 'label': '存在多个原件版本，未自动选择；仅核对代号恢复' if reference['ambiguous'] else '未提供可用原件，不能确认与原件一致', 'reference': reference}
    path = Path(reference['path'])
    before_hash = reference['hash']
    differences = 0
    counts = {'cell': 0, 'structure': 0, 'text': 0, 'numeric': 0, 'date': 0, 'formula': 0}
    pairs = table_pairs(path, output)
    try:
        for location, old, new, old_type, new_type, category in pairs:
            if old != new or (old_type == 'f') != (new_type == 'f'):
                differences += 1
                counts[category] += 1
                kind = category
                if old_type == 'f' or new_type == 'f':
                    kind = '公式'
                    counts['formula'] += 1
                elif isinstance(old, (date, datetime, time)) or isinstance(new, (date, datetime, time)):
                    kind = '日期'
                    counts['date'] += 1
                elif isinstance(old, (int, float)) or isinstance(new, (int, float)):
                    kind = '数值'
                    counts['numeric'] += 1
                operation.item(location, old, new, kind,
                               action='difference', context='前值=对照文件，后值=还原结果；差异不自动判断对错')
    finally:
        pairs.close()
    changed_parts, auxiliary_parts = [], []
    if path.suffix.lower() == '.xlsx':
        from files import xml, Q
        from lxml import etree as ET

        def layout(data):
            root = xml(data)
            for cell in root.iter(Q + 'c'):
                cell.attrib.pop('t', None)
                for child in list(cell):
                    if child.tag in (Q + 'v', Q + 'is', Q + 'f'):
                        cell.remove(child)
            return ET.tostring(root, method='c14n')

        with zipfile.ZipFile(path) as a, zipfile.ZipFile(output) as b:
            names = sorted(set(a.namelist()) | set(b.namelist()))
            for name in names:
                is_layout = name.startswith('xl/worksheets/') and name.endswith('.xml')
                is_format = name.startswith(('xl/styles', 'xl/theme/', 'xl/drawings/'))
                if name == 'xl/sharedStrings.xml':
                    continue
                changed = name not in a.namelist() or name not in b.namelist()
                if not changed:
                    if is_layout:
                        changed = layout(a.read(name)) != layout(b.read(name))
                    elif not is_format and name.endswith(('.xml', '.rels')):
                        changed = ET.tostring(xml(a.read(name)), method='c14n') != ET.tostring(xml(b.read(name)), method='c14n')
                    else:
                        changed = a.read(name) != b.read(name)
                if changed:
                    if is_layout or is_format:
                        changed_parts.append(name)
                        operation.item(name, '对照文件格式结构', '格式结构XML或部件字节有变化，视觉效果需复核', '格式结构部件', action='difference')
                    else:
                        auxiliary_parts.append(name)
                        operation.item(name, '对照文件部件', '其他XML、缓存或文档属性有变化，需复核', '其他部件', action='difference')
    if digest(path) != before_hash:
        raise ValueError('比对期间原件发生变化，已取消本次结果。')
    byte_equal = digest(output) == before_hash
    wrong_reference = bool(reference['expected_hash'] and not reference['hash_matches_record'])
    if wrong_reference:
        status, label = 'reference_mismatch', '所选原件与脱敏时记录的哈希不同，不能确认原件一致'
    elif differences or changed_parts or auxiliary_parts:
        status, label = 'differences', '发现差异，需人工复核；不自动判定 AI 修改正确或错误'
    elif byte_equal and reference['hash_matches_record'] and reference['trusted_original']:
        status, label = 'exact_match', '还原文件与脱敏时原件哈希一致'
    elif byte_equal and reference['legacy_index']:
        status, label = 'legacy_reference_exact', '与旧索引所指文件哈希一致；旧版来源关联需复核'
    elif byte_equal:
        status, label = 'selected_reference_exact', '与人工指定对照文件哈希一致；来源关联未自动证明'
    else:
        status, label = 'data_match', '单元格、结构及公式文本与对照一致；文件字节不同，不声明完全一致'
    return {'status': status, 'label': label, 'differences': differences, 'counts': counts,
            'changed_format_parts': changed_parts, 'byte_equal': byte_equal, 'reference': reference,
            'changed_auxiliary_parts': auxiliary_parts,
            'scope': '单元格、日期、数值、公式文本、表名、隐藏状态、行列；样式部件字节变化提示；不计算公式、不验证 AI 分析语义、不保证视觉排版完全一致'}


def record_original_copy(source, target, operation):
    count = 0
    pairs = table_pairs(source, target)
    try:
        for location, old, new, old_type, new_type, category in pairs:
            if old != new or type(old) is not type(new):
                tag = TAG.search(old) if isinstance(old, str) else None
                operation.item(location, old, new, tag['kind'] if tag else category,
                               action='restore_from_original', context='通过已验证原件生成副本；此处是实际字段前后值')
                count += len(TAG.findall(old)) if isinstance(old, str) else 0
    finally:
        pairs.close()
    if Path(source).suffix.lower() == '.xlsx':
        from files import xml, Q

        def text_fields(data, part):
            root = xml(data)
            values = {}
            for node in root.iter():
                if part.startswith('xl/worksheets/') and any(parent.tag == Q + 'c' for parent in [node, *node.iterancestors()]):
                    continue  # Logical cells were recorded above.
                path = node.getroottree().getpath(node)
                if node.text and node.text.strip():
                    values[path] = node.text
                for name, value in node.attrib.items():
                    if part == 'xl/workbook.xml' and node.tag == Q + 'sheet' and name == 'name':
                        continue
                    values[path + '@' + name] = value
            return values

        with zipfile.ZipFile(source) as a, zipfile.ZipFile(target) as b:
            for part in sorted(set(a.namelist()) | set(b.namelist())):
                old = a.read(part) if part in a.namelist() else b''
                new = b.read(part) if part in b.namelist() else b''
                if old == new:
                    continue
                operation.item(part, hashlib.sha256(old).hexdigest(), hashlib.sha256(new).hexdigest(), '部件哈希',
                               action='restore_part_from_original', context='整个文件已与记录原件哈希匹配；此处记录该部件恢复前后哈希')
                if not part.endswith(('.xml', '.rels')) or part == 'xl/sharedStrings.xml' or not old or not new:
                    continue
                left, right = text_fields(old, part), text_fields(new, part)
                for location in sorted(set(left) | set(right)):
                    before, after = left.get(location), right.get(location)
                    if before != after and ((before and TAG.search(before)) or (after and TAG.search(after))):
                        operation.item(part + ':' + location, before, after, '元数据/缓存', action='restore_from_original')
                        count += len(TAG.findall(before or ''))
    return count


def restore_text(project, text):
    operation = Operation(project, 'restore_text', source='窗口粘贴文字', source_hash=text_hash(text))
    changes = []
    def record(change):
        changes.append(change)
        operation.callback(f'字符{change["start"] + 1}至{change["end"]}')(change)
    try:
        project.validate_restore_mapping()
        output, count = project.substitute(text, reverse=True, record_change=record)
        cursor, pieces = 0, []
        for change in changes:
            if text[change['start']:change['end']] != change['before'] or change['start'] < cursor:
                raise ValueError('文字还原位置核对失败。')
            pieces.extend([text[cursor:change['start']], change['after']])
            cursor = change['end']
        pieces.append(text[cursor:])
        if ''.join(pieces) != output:
            raise ValueError('文字还原前后核对失败。')
        operation.finish('unverified', '代号及其余文字核对通过；未提供原文，未校验 AI 分析内容',
                         {'input_chars': len(text), 'output_chars': len(output), 'restored_occurrences': count,
                          'token_check': 'passed', 'baseline_check': 'no_reference', 'text_body_saved_separately': False, 'context_snippets_saved': True}, text_hash(output))
        return output, count, operation.id
    except Exception as error:
        already_recorded = {(c['start'], c['end']) for c in changes if c.get('unresolved')}
        for match in TAG.finditer(text):
            if (match.start(), match.end()) in already_recorded:
                continue
            operation.item(f'字符{match.start() + 1}至{match.end()}', match.group(), '', match['kind'],
                           action='unresolved', start=match.start(), end=match.end(), context=text[max(0, match.start() - 30):match.end() + 30])
        operation.finish('failed', '还原失败，未改写窗口文字', {'error': str(error), 'input_chars': len(text), 'text_body_saved_separately': False, 'context_snippets_saved': True})
        raise
