"""Preserve XLSX package parts; never execute workbook macros or links."""
import csv
import copy
import io
import os
import re
import shutil
import tempfile
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, unquote
from lxml import etree as ET
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string
from core import TAG, digest
import rules as rule_settings
from rules import IDENTIFIER_KINDS
from audit import Operation

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
Q = '{' + NS + '}'


def xml(data):
    return ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False))


def kind_of(header, settings=None):
    settings = settings or rule_settings.preset()
    if rule_settings.business_group(header):
        return '__business__'
    if rule_settings.KEEP_HEADER.search(str(header)):
        return '__keep__'
    kinds = [kind for kind, pattern in rule_settings.labels_for(settings).items() if pattern.search(str(header))]
    if '企业' in settings['enabled'] and rule_settings.company_header_for(settings).search(str(header)):
        kinds.append('企业')
    return kinds[0] if len(kinds) == 1 else ''


def csv_data(path):
    data = Path(path).read_bytes()
    try:
        text = data.decode('utf-8-sig')
        encoding = 'utf-8-sig'
    except UnicodeDecodeError:
        text, encoding = data.decode('gb18030'), 'gb18030'
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text, newline=''), dialect)), dialect, encoding


def column_headers(rows, settings=None, check_precision=True):
    headers = {}
    for row_index, row in enumerate(rows, 1):
        for col_index, value in enumerate(row):
            if check_precision and kind_of(headers.get(col_index, ''), settings) in IDENTIFIER_KINDS and isinstance(value, (int, float)) and not isinstance(value, bool):
                if abs(value) >= 10**15:
                    raise ValueError('敏感号码以超过15位的 Excel 数值存储，可能已丢失精度。请从原始来源重新导出为文本号码。')
                if float(value).is_integer():
                    value = int(value)
            text = '' if value is None else str(value)
            if len(text) <= 30 and kind_of(text, settings) and not re.search(r'\d', text):
                headers[col_index] = text
            yield row_index, col_index, text, headers.get(col_index, '')


def preflight(path):
    path = Path(path)
    if path.suffix.lower() in ('.pdf', '.png', '.jpg', '.jpeg'):
        return
    if path.suffix.lower() in ('.csv', '.txt'):
        return
    if path.suffix.lower() != '.xlsx':
        raise ValueError('支持 XLSX/CSV/TXT/PDF/PNG/JPG。旧版 XLS 请用“转换旧版 XLS”（需本机 Excel）。')
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if sum(i.file_size for i in infos) > 512 * 1024 * 1024:
            raise ValueError('解压后超过512MB，请拆分文件。')
        blocked = [i.filename for i in infos if i.filename.startswith(('xl/media/', 'xl/embeddings/', 'xl/activeX/', '_xmlsignatures/', 'customXml/')) or i.filename.lower().endswith(('.bin', '.png', '.jpg', '.jpeg', '.gif', '.tif', '.tiff', '.bmp', '.emf', '.wmf', '.webp'))]
        if blocked:
            raise ValueError('含图片、嵌入对象、签名或二进制内容，无法检查其中隐私，暂不导出：' + ', '.join(blocked[:3]))


def records(path, settings=None, project=None, *, check_precision=True):
    path = Path(path)
    preflight(path)
    if path.suffix.lower() in ('.pdf', '.png', '.jpg', '.jpeg'):
        if project is None:
            raise ValueError('图片/PDF 识别需要打开客户项目。')
        from visual_files import records as visual_records
        yield from visual_records(project, path)
    elif path.suffix.lower() == '.txt':
        yield str(path), '文本', path.read_text(encoding='utf-8-sig'), ''
    elif path.suffix.lower() == '.csv':
        rows, _, _ = csv_data(path)
        for row, col, text, header in column_headers(rows, settings, check_precision):
            yield str(path), f'行{row}列{col + 1}', text, header
    else:
        book = load_workbook(path, read_only=True, data_only=False, keep_links=True)
        try:
            for sheet in book:
                yield str(path), f'工作表:{sheet.title}', sheet.title, ''
                for row, col, text, header in column_headers(sheet.values, settings, check_precision):
                    yield str(path), f'{sheet.title}!行{row}列{col + 1}', text, header
        finally:
            book.close()
        # Include metadata, comments, shapes, chart caches, headers and relationship URLs.
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if not name.endswith(('.xml', '.rels')):
                    continue
                root = xml(archive.read(name))
                for node in root.iter():
                    local = ET.QName(node).localname
                    if local in ('t', 'v', 'f', 'definedName', 'author', 'creator', 'lastModifiedBy', 'title', 'subject', 'description', 'keywords', 'Company', 'Manager', 'oddHeader', 'evenHeader', 'firstHeader', 'oddFooter', 'evenFooter', 'firstFooter') and node.text:
                        # Cell values are scanned above with column context. Do not reclassify their IDs.
                        fragmented = local == 't' and any(ET.QName(parent).localname in ('si', 'is') for parent in node.iterancestors())
                        if not fragmented and (local not in ('v', 'f') or not name.startswith('xl/worksheets/')):
                            yield str(path), name, node.text, ''
                    if local in ('si', 'is') and not name.startswith('xl/worksheets/') and name != 'xl/sharedStrings.xml':
                        text = ''.join(node.itertext())
                        if text:
                            yield str(path), name + ':富文本', text, ''
                    for key, value in node.attrib.items():
                        if ET.QName(key).localname in ('Target', 'tooltip', 'display', 'descr', 'title', 'name', 'text'):
                            yield str(path), name + ':属性', unquote(value), ''


def excel_convert(source, target):
    """Optional legacy conversion through installed Excel, macros and updates disabled."""
    import pythoncom
    import win32com.client
    source, target = Path(source).resolve(), Path(target).resolve()
    if source.suffix.lower() != '.xls' or target.suffix.lower() != '.xlsx' or target.exists():
        raise ValueError('请选择旧版 XLS 和尚不存在的 XLSX 目标文件。')
    pythoncom.CoInitialize()
    app = book = None
    try:
        app = win32com.client.DispatchEx('Excel.Application')
        app.Visible = False
        app.DisplayAlerts = False
        app.EnableEvents = False
        app.AutomationSecurity = 3
        book = app.Workbooks.Open(str(source), UpdateLinks=0, ReadOnly=True, IgnoreReadOnlyRecommended=True)
        book.SaveAs(str(target), FileFormat=51)
    except Exception as error:
        raise ValueError('旧版 XLS 转换需要本机安装 Microsoft Excel；转换失败：' + str(error)) from error
    finally:
        if book:
            book.Close(False)
        if app:
            app.Quit()
        pythoncom.CoUninitialize()


def formula_text(project, text, reverse=False, sheet_names=None, allow_legacy=False):
    # Only names can change outside quoted Excel strings; numeric constants stay numeric.
    parts = re.split(r'("(?:[^"]|"")*")', text)
    count = 0
    for i, part in enumerate(parts):
        if not i % 2:
            for old, new in sorted((sheet_names or {}).items(), key=lambda pair: len(pair[0]), reverse=True):
                part = part.replace("'" + old.replace("'", "''") + "'!", "'" + new.replace("'", "''") + "'!")
                part = re.sub(r"(?<![\w'])" + re.escape(old) + '!', lambda match: "'" + new.replace("'", "''") + "'!", part)
        if not i % 2 or re.fullmatch(r'"[\d.,%￥¥$+ /:年月日-]+"', part):
            parts[i] = part
            continue
        new, hits = project.substitute(part, reverse=reverse, allow_legacy=allow_legacy)
        parts[i] = new
        count += hits
    return ''.join(parts), count


def transform_xlsx(project, source, target, reverse, allow_legacy=False, operation=None):
    count = 0
    headers_by_part = {}
    titles_by_part = {}
    with zipfile.ZipFile(source) as original:
        # Locate each actual worksheet part using workbook relationships.
        rels = xml(original.read('xl/_rels/workbook.xml.rels'))
        targets = {r.get('Id'): r.get('Target') for r in rels}
        workbook = xml(original.read('xl/workbook.xml'))
        for sheet in workbook.findall('.//' + Q + 'sheet'):
            rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            name = targets[rid]
            name = name.lstrip('/') if name.startswith('/') else 'xl/' + name
            headers_by_part[name] = {}
            titles_by_part[name] = sheet.get('name')
        # Determine number columns from original values, including shared strings.
        strings = []
        string_elements = []
        if 'xl/sharedStrings.xml' in original.namelist():
            string_elements = xml(original.read('xl/sharedStrings.xml')).findall(Q + 'si')
            strings = [''.join(n.itertext()) for n in string_elements]
        for name, headers in headers_by_part.items():
            current = {}
            for cell in xml(original.read(name)).iter(Q + 'c'):
                address = cell.get('r', '')
                col = re.sub(r'\d', '', address)
                v = cell.find(Q + 'v')
                text = (v.text or '') if v is not None else ''.join(cell.itertext())
                if cell.get('t') == 's' and v is not None:
                    text = strings[int(v.text)]
                if len(text) <= 30 and kind_of(text, project.rules) and not re.search(r'\d', text):
                    current[col] = kind_of(text, project.rules)
                headers[address] = current.get(col, '')
                if current.get(col) and current.get(col) not in ('__keep__', '__business__') and cell.find(Q + 'f') is not None:
                    if not reverse:
                        raise ValueError('敏感字段列中含公式，无法保证公式及缓存均已脱敏。请先将该列复制为数值。')

        current_location = 'Excel结构'

        def xml_location(node, part):
            for parent in [node, *node.iterancestors()]:
                if ET.QName(parent).localname == 'c' and parent.get('r') and part in titles_by_part:
                    return titles_by_part[part] + '!' + parent.get('r')
            return part + ':' + node.getroottree().getpath(node)

        def replace(text, kind='', place=None):
            nonlocal count
            result, hits = project.substitute(text, reverse=reverse, number_kind=kind, allow_legacy=allow_legacy,
                                              record_change=operation.callback(place or current_location) if operation else None)
            count += hits
            return result

        # A new long company placeholder may exceed Excel's 31-character sheet-name limit.
        sheet_names = {}
        for sheet in workbook.findall('.//' + Q + 'sheet'):
            old = sheet.get('name')
            new = project.sheet_name(old, reverse, allow_legacy)
            if len(new) > 31:
                raise ValueError('替换后的工作表名称超过31字符，请在审核表中缩短该企业替换值。')
            if new in sheet_names.values():
                raise ValueError('替换后出现重复工作表名，请调整审核替换值。')
            sheet_names[old] = new
            if operation and old != new:
                operation.item('工作表名称:' + old, old, new, '表名')

        with zipfile.ZipFile(target, 'w') as output:
            output.comment = (b'' if original.comment.startswith(b'LocalRedactor:') else original.comment) if reverse else b'LocalRedactor:' + project.project_id.encode('ascii') + (b':' + operation.id.encode('ascii') if operation else b'')
            for info in original.infolist():
                data = original.read(info.filename)
                if not info.filename.endswith(('.xml', '.rels')):
                    output.writestr(info, data)
                    continue
                root = xml(data)
                changed = False
                if info.filename == 'xl/sharedStrings.xml':
                    # All references are expanded below, so no unused original strings remain.
                    for child in list(root):
                        root.remove(child)
                    root.set('count', '0')
                    root.set('uniqueCount', '0')
                    changed = True
                if info.filename in headers_by_part:
                    for cell in root.iter(Q + 'c'):
                        if cell.get('t') == 's':
                            value = cell.find(Q + 'v')
                            container = ET.Element(Q + 'is')
                            for child in string_elements[int(value.text)]:
                                container.append(copy.deepcopy(child))
                            cell.remove(value)
                            cell.append(container)
                            cell.set('t', 'inlineStr')
                            changed = True
                # Join rich-text runs for matching, preserving run elements and formatting.
                for parent in list(root.iter()):
                    if ET.QName(parent).localname not in ('si', 'is'):
                        continue
                    nodes = list(parent.iter(Q + 't'))
                    if not nodes:
                        continue
                    text = ''.join(n.text or '' for n in nodes)
                    kind = ''
                    if ET.QName(parent).localname == 'is':
                        cell = parent.getparent()
                        kind = headers_by_part.get(info.filename, {}).get(cell.get('r'), '')
                        if not kind and info.filename in titles_by_part:
                            address = cell.get('r')
                            location = f'{titles_by_part[info.filename]}!行{re.sub("[^0-9]", "", address)}列{column_index_from_string(re.sub("[0-9]", "", address))}'
                            kind = project.field_kind(source, location, text)
                    new = replace(text, kind, xml_location(parent, info.filename))
                    if new != text:
                        nodes[0].text = new
                        for node in nodes[1:]:
                            node.text = ''
                        changed = True
                for node in list(root.iter()):
                    current_location = xml_location(node, info.filename)
                    local = ET.QName(node).localname
                    kind = ''
                    if local == 'v' and info.filename not in headers_by_part and node.text:
                        # Chart/external caches can duplicate already-masked cell values.
                        new = replace(node.text)
                        if new != node.text:
                            if re.fullmatch(r'[-+]?\d+(?:\.\d+)?(?:[Ee][-+]?\d+)?', node.text):
                                raise ValueError('图表或其他缓存中包含敏感号码，无法安全保留其数值结构，暂不导出。')
                            node.text, changed = new, True
                    if local == 'v' and info.filename in headers_by_part:
                        cell = node.getparent()
                        if cell.find(Q + 'f') is not None:
                            if cell.get('t') == 'str' and node.text:
                                new = replace(node.text)
                                if new != node.text:
                                    node.text, changed = new, True
                            continue
                        if cell.get('t') not in (None, 'n', 'str'):
                            continue
                        kind = headers_by_part[info.filename].get(cell.get('r'), '')
                        text = node.text or ''
                        if not kind:
                            address = cell.get('r')
                            location = f'{titles_by_part[info.filename]}!行{re.sub("[^0-9]", "", address)}列{column_index_from_string(re.sub("[0-9]", "", address))}'
                            kind = project.field_kind(source, location, text)
                        if cell.get('t') in (None, 'n') and kind not in IDENTIFIER_KINDS:
                            continue
                        if kind and cell.get('t') in (None, 'n'):
                            try:
                                value = Decimal(text)
                                if value == value.to_integral_value():
                                    text = str(int(value))
                            except InvalidOperation:
                                pass
                        new = replace(text, kind)
                        if new != text:
                            # Preserve number formats and cell styles; identifiers become text.
                            node.tag = Q + 't'
                            container = ET.Element(Q + 'is')
                            cell.remove(node)
                            container.append(node)
                            cell.append(container)
                            cell.set('t', 'inlineStr')
                            node.text = new
                            changed = True
                        continue
                    if node.text and local in ('t', 'f', 'definedName', 'author', 'creator', 'lastModifiedBy', 'title', 'subject', 'description', 'keywords', 'Company', 'Manager', 'oddHeader', 'evenHeader', 'firstHeader', 'oddFooter', 'evenFooter', 'firstFooter'):
                        if local == 't' and any(ET.QName(parent).localname in ('si', 'is') for parent in node.iterancestors()):
                            continue
                        # Formula sheet references and quoted strings follow text replacements.
                        text = node.text
                        if local in ('f', 'definedName'):
                            new, hits = formula_text(project, text, reverse, sheet_names, allow_legacy)
                            count += hits
                            if operation and new != text:
                                operation.item(current_location, text, new, '公式', action='formula_restore' if reverse else 'formula_replace')
                        else:
                            new = replace(text)
                        if new != text:
                            node.text, changed = new, True
                    for key, value in list(node.attrib.items()):
                        if ET.QName(key).localname in ('Target', 'tooltip', 'display', 'descr', 'title', 'name', 'text'):
                            decoded = unquote(value) if ET.QName(key).localname == 'Target' else value
                            if info.filename == 'xl/workbook.xml' and local == 'sheet' and key == 'name':
                                new = sheet_names[value]
                            else:
                                new = replace(decoded, place=current_location + '@' + key)
                            if '%' in value and new != decoded:
                                new = quote(new, safe=":/?#[]@!$&'()*+,;=\\")
                            elif new == decoded:
                                new = value
                            if new != value:
                                node.set(key, new)
                                changed = True
                output.writestr(info, ET.tostring(root, encoding='UTF-8', xml_declaration=True) if changed else data)
    return count


def _export_file(project, source, target, reverse=False, expected_hash=None, details=None, reference=None, operation=None):
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or target.exists():
        raise ValueError('不能覆盖原文件或已有文件。')
    preflight(source)
    if source.suffix.lower() != target.suffix.lower():
        raise ValueError('输入和输出扩展名必须一致。')
    source_hash = digest(source)
    if details is not None:
        details.update({'validation': {'status': 'not_run'}, 'replacements': 0, 'source_hash': source_hash})
    if expected_hash and source_hash != expected_hash:
        raise ValueError('源文件在审核后发生变化，请重新识别。')
    if source.suffix.lower() in ('.pdf', '.png', '.jpg', '.jpeg'):
        from visual_files import export as visual_export
        return visual_export(project, source, target, reverse, details, reference, operation)
    if reverse:
        from restoration import reference_info, compare_reference, record_original_copy
        project.validate_restore_mapping()
        reference = reference_info(project, source, reference)
        if reference['exact_copy_allowed']:
            # Exact restoration including all formatting, numeric types and package bytes.
            with target.open('xb') as stream, Path(reference['path']).open('rb') as original:
                shutil.copyfileobj(original, stream)
            if digest(target) != reference['hash']:
                target.unlink()
                raise ValueError('还原期间原件发生变化，已取消本次结果。')
            try:
                count = record_original_copy(source, target, operation) if operation else 0
                comparison = compare_reference(project, target, reference, operation)
                if digest(source) != source_hash:
                    raise ValueError('待还原文件在处理期间发生变化，已取消本次结果。')
                if details is not None:
                    details.update({'validation': {'status': 'passed', 'scope': '从已验证原件生成副本，输出哈希再次匹配'},
                                    'replacements': count, 'restore_mode': 'original_copy', 'comparison': comparison})
                return count
            except Exception:
                target.unlink(missing_ok=True)
                raise
    allow_legacy = reference['allow_legacy'] if reverse else False
    if not reverse and any(TAG.search(record[2]) for record in records(source, project.rules)):
        raise ValueError('输入含已脱敏代号，请勿重复处理。')
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    os.close(descriptor)
    try:
        count = 0
        suffix = source.suffix.lower()
        if suffix == '.xlsx':
            count = transform_xlsx(project, source, temporary, reverse, allow_legacy, operation)
        elif suffix == '.csv':
            rows, dialect, encoding = csv_data(source)
            for row, col, text, header in column_headers(rows, project.rules):
                kind = kind_of(header, project.rules) or project.field_kind(source, f'行{row}列{col + 1}', text)
                new, hits = project.substitute(text, reverse=reverse, number_kind=kind, allow_legacy=allow_legacy,
                                              record_change=operation.callback(f'行{row}列{col + 1}') if operation else None)
                rows[row - 1][col] = new
                count += hits
            with open(temporary, 'w', encoding=encoding, newline='') as stream:
                csv.writer(stream, dialect).writerows(rows)
        else:
            text = source.read_text(encoding='utf-8-sig')
            new, count = project.substitute(text, reverse=reverse, allow_legacy=allow_legacy,
                                           record_change=operation.callback('文本') if operation else None)
            Path(temporary).write_text(new, encoding='utf-8-sig')
        if digest(source) != source_hash:
            raise ValueError('源文件在处理期间发生变化，本次结果已取消，请重新识别。')
        if not reverse:
            from validation import verify_export
            validation = verify_export(project, source, temporary)
            from validation import privacy_check
            details['privacy'] = privacy_check(project, temporary, target)
        else:
            from restoration import verify_tokens, compare_reference
            validation = verify_tokens(project, source, temporary, allow_legacy)
            comparison = compare_reference(project, temporary, reference, operation)
            if details is not None:
                details.update({'restore_mode': 'mapping', 'comparison': comparison})
        if details is not None:
            details.update({'validation': validation, 'replacements': count})
        if digest(source) != source_hash:
            raise ValueError('输入文件在校验期间发生变化，已取消本次结果。')
        # Rename on Windows does not replace existing files.
        Path(temporary).rename(target)
        try:
            with project.db:
                project.db.execute('INSERT OR REPLACE INTO files VALUES (?,?,?,?)', (digest(target), str(source), source_hash, 'restore' if reverse else 'mask'))
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return count
    finally:
        Path(temporary).unlink(missing_ok=True)


def export_file(project, source, target, reverse=False, expected_hash=None, details=None, reference=None, batch_id=''):
    source, target = Path(source).resolve(), Path(target).resolve()
    operation = Operation(project, 'restore_file' if reverse else 'mask_file', source, target, batch_id=batch_id)
    result = {'operation_id': operation.id}
    created = False
    try:
        count = _export_file(project, source, target, reverse, expected_hash, result, reference, operation)
        created = True
        comparison = result.get('comparison', {})
        if reverse:
            status = 'unverified' if comparison.get('status') in ('no_reference', 'legacy_reference_exact') else 'with_differences' if comparison.get('status') in ('differences', 'reference_mismatch') else 'succeeded'
            verification = comparison.get('label', '未完成原件比对')
        else:
            status, verification = 'succeeded', result['privacy']['summary']
        result['history_status'] = status
        result.update(operation.finish(status, verification, result, digest(target)))
        if details is not None:
            details.update(result)
        return count
    except Exception as error:
        if created:
            target.unlink(missing_ok=True)
        result.update({'history_status': 'failed', 'error': str(error)})
        operation.finish('failed', '操作失败，没有确认最终输出', result)
        if details is not None:
            details.update(result)
        raise
