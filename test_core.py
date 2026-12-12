import csv
import tempfile
import zipfile
from pathlib import Path
from datetime import datetime
from lxml import etree as ET
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.comments import Comment
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont

from core import Candidate, Project, company_display, digest, number_display, scan
from files import Q, export_file, records, xml


def expect_error(action, description):
    try:
        action()
    except ValueError:
        return
    raise AssertionError(description)


def approve(items):
    for item in items:
        item.approved = True


def test():
    assert number_display('123456', '发票', 1) == '00…56〔发票00000001〕'
    assert number_display('12345678', '发票', 2) == '12…78〔发票00000002〕'
    assert number_display('123456789', '账号', 3) == '1234…6789〔账号00000003〕'
    assert number_display('001', '证件', 1).startswith('00…01')
    assert company_display('河北雄峰科技有限公司', 1) == '河北XF科技有限公司〔企业00000001〕'
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        folder = Path(folder)
        p = Project(folder / 'project.db')
        book = Workbook()
        sheet = book.active
        sheet.title = '河北雄峰科技有限公司'
        sheet.append(['公司名称', '银行账号', '发票号码', '金额', '日期', '摘要', '公式'])
        sheet.append(['河北雄峰科技有限公司', '6222123456789012345', '123456', 123456, datetime(2026, 1, 2), '雄峰科技付款，凭证号123456', '=D2*2'])
        sheet.append(['北京雄峰科技有限公司', '6222999999999012345', '00012345', -123.45, datetime(2026, 2, 3), '发票号码：00012345', "='河北雄峰科技有限公司'!D2"])
        sheet['A2'].font = Font(bold=True, color='FF0000')
        sheet['D2'].number_format = '#,##0.00'
        sheet['F4'] = CellRichText('收到', TextBlock(InlineFont(b=True), '河北雄峰'), '科技有限公司的货款')
        sheet['H1'].comment = Comment('河北雄峰科技有限公司', '河北雄峰科技有限公司')
        sheet.merge_cells('H3:I3')
        sheet.row_dimensions[2].height = 27
        sheet.column_dimensions['A'].width = 30
        sheet.freeze_panes = 'B2'
        hidden = book.create_sheet('隐藏表')
        hidden.sheet_state = 'hidden'
        hidden.append(['统一社会信用代码', '证件号'])
        hidden.append(['91130100MA1234567X', 123456])
        source = folder / 'original.xlsx'
        book.save(source)
        original_hash = digest(source)
        findings = scan(p, records(source))
        originals = {c.original for c in findings}
        assert {'河北雄峰科技有限公司', '雄峰科技', '6222123456789012345', '123456', '91130100MA1234567X'} <= originals
        assert any(not c.approved for c in findings if c.original == '雄峰科技')
        expect_error(lambda: p.save_review(findings, 'unreviewed'), 'pending review must block')
        assert p.entries() == []
        # Two full names share this alias: reviewer explicitly chooses the Hebei company.
        for item in findings:
            if item.original == '雄峰科技':
                item.replacement = p.scope('XF科技〔企业00000001〕')
        approve(findings)
        p.save_review(findings, 'batch1')
        expect_error(lambda: p.save_review([Candidate('企业', '不同公司', findings[0].replacement, True)], 'collision'), 'ambiguous replacement must not silently skip')
        assert not any(old == '不同公司' for _, old, _ in p.entries())
        output = folder / 'masked.xlsx'
        hits = export_file(p, source, output)
        assert hits > 0
        assert digest(source) == original_hash
        checked = load_workbook(output)
        first = checked.worksheets[0]
        assert first['A2'].value.startswith('河北XF科技有限公司')
        assert first['D2'].value == 123456  # Same digits as invoice, different semantics.
        assert first['E2'].value == datetime(2026, 1, 2)
        assert first['D3'].value == -123.45
        assert first['G2'].value == '=D2*2'
        assert '河北雄峰' not in first['G3'].value
        assert first['A2'].font.bold and first['A2'].font.color.rgb == '00FF0000'
        assert first['D2'].number_format == '#,##0.00'
        assert first['F2'].value == p.scope('XF科技〔企业00000001〕') + '付款，凭证号123456'
        assert '河北雄峰' not in first['F4'].value
        assert str(first['C2'].value).startswith('00…56')
        assert first.row_dimensions[2].height == 27
        assert first.column_dimensions['A'].width == 30
        assert 'H3:I3' in first.merged_cells
        assert first.freeze_panes == 'B2'
        assert checked.worksheets[1].sheet_state == 'hidden'
        assert '河北雄峰' not in first['H1'].comment.text
        assert '河北雄峰' not in first['H1'].comment.author
        checked.close()
        # Excel-written files commonly use shared strings, unlike openpyxl's inline strings.
        shared = folder / 'shared.xlsx'
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(shared, 'w') as after:
            strings = ET.Element(Q + 'sst', nsmap={None: Q[1:-1]})
            for info in before.infolist():
                data = before.read(info.filename)
                if info.filename.startswith('xl/worksheets/') and info.filename.endswith('.xml'):
                    part = xml(data)
                    for cell in part.iter(Q + 'c'):
                        inline = cell.find(Q + 'is')
                        if inline is not None:
                            index = len(strings)
                            item = ET.SubElement(strings, Q + 'si')
                            for child in list(inline):
                                item.append(child)
                            cell.remove(inline)
                            ET.SubElement(cell, Q + 'v').text = str(index)
                            cell.set('t', 's')
                    data = ET.tostring(part)
                elif info.filename == '[Content_Types].xml':
                    part = xml(data)
                    ET.SubElement(part, '{http://schemas.openxmlformats.org/package/2006/content-types}Override', PartName='/xl/sharedStrings.xml', ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml')
                    data = ET.tostring(part)
                elif info.filename == 'xl/_rels/workbook.xml.rels':
                    part = xml(data)
                    ET.SubElement(part, '{http://schemas.openxmlformats.org/package/2006/relationships}Relationship', Id='rSharedStrings', Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings', Target='sharedStrings.xml')
                    data = ET.tostring(part)
                after.writestr(info, data)
            strings.set('count', str(len(strings)))
            strings.set('uniqueCount', str(len(strings)))
            after.writestr('xl/sharedStrings.xml', ET.tostring(strings))
        export_file(p, shared, folder / 'shared-masked.xlsx')
        shared_book = load_workbook(folder / 'shared-masked.xlsx')
        assert str(shared_book.worksheets[0]['C2'].value).startswith('00…56')
        assert shared_book.worksheets[0]['D2'].value == 123456
        assert '河北雄峰' not in shared_book.worksheets[0]['F4'].value
        shared_book.close()
        with zipfile.ZipFile(folder / 'shared-masked.xlsx') as archive:
            assert len(xml(archive.read('xl/sharedStrings.xml'))) == 0
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(output) as after:
            assert before.namelist() == after.namelist()
            assert before.read('xl/styles.xml') == after.read('xl/styles.xml')
        restored = folder / 'restored.xlsx'
        export_file(p, output, restored, reverse=True)
        assert digest(restored) == original_hash
        p.db.close()
        p = Project(folder / 'project.db')
        token = next(new for kind, old, new in p.entries() if old == '河北雄峰科技有限公司')
        assert p.substitute(token, reverse=True)[0] == '河北雄峰科技有限公司'
        assert p.trace('企业00000001')
        expect_error(lambda: p.substitute('错误〔企业99999999〕', reverse=True), 'unknown token must block')
        expect_error(lambda: export_file(p, source, source), 'cannot overwrite source')
        expect_error(lambda: scan(p, records(output)), 'cannot scan a masked file again')
        # AI-created text/file restoration uses the same project mapping.
        ai = folder / 'ai.txt'
        ai.write_text('分析：' + token, encoding='utf-8')
        export_file(p, ai, folder / 'ai-restored.txt', reverse=True)
        assert '河北雄峰科技有限公司' in (folder / 'ai-restored.txt').read_text(encoding='utf-8-sig')
        # CSV retains ordinary amounts and voucher numbers, including negative values.
        source_csv = folder / 'original.csv'
        source_csv.write_text('公司名称,发票号码,金额,凭证号\n河北雄峰科技有限公司,123456,-123456,123456\n', encoding='utf-8-sig')
        csv_findings = scan(p, records(source_csv))
        approve(csv_findings)
        p.save_review(csv_findings, 'csv')
        export_file(p, source_csv, folder / 'masked.csv')
        with (folder / 'masked.csv').open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.reader(stream))
        assert rows[1][1].startswith('00…56')
        assert rows[1][2:] == ['-123456', '123456']
        # Numeric account cells become text; formatting elsewhere remains intact.
        numeric = Workbook()
        numeric.active.append(['银行账号', '金额'])
        numeric.active.append([123456, 123456])
        numeric_path = folder / 'numeric.xlsx'
        numeric.save(numeric_path)
        nums = scan(p, records(numeric_path))
        approve(nums)
        p.save_review(nums, 'nums')
        export_file(p, numeric_path, folder / 'numeric-masked.xlsx')
        numbook = load_workbook(folder / 'numeric-masked.xlsx')
        assert str(numbook.active['A2'].value).startswith('00…56')
        assert numbook.active['B2'].value == 123456
        numbook.close()
        # Unsafe binary/image parts block export rather than pretending they were scanned.
        binary = folder / 'embedded.xlsx'
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(binary, 'w') as after:
            for info in before.infolist():
                after.writestr(info, before.read(info.filename))
            after.writestr('xl/media/image1.png', b'not-an-image')
        expect_error(lambda: list(records(binary)), 'embedded image must block')
        other = Project(folder / 'other.db')
        assert other.entries() == []
        expect_error(lambda: other.substitute(token, reverse=True), 'wrong project must block')
        other.db.close()
        p.db.close()
    print('PASS: number rules; auto extraction; review gate; company aliases; XLSX formatting/formulas/hidden sheets/comments; amount preservation; original hash; exact and AI-text restoration; CSV; numeric cells; trace; binary blocking; project isolation')


if __name__ == '__main__':
    test()
