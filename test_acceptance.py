"""Synthetic business acceptance cases; no real client data or accuracy claims."""
import json
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import zipfile
from openpyxl import Workbook, load_workbook
import files
from core import Project, digest, scan
from files import export_file, records
from reports import write_report
import rules
from test_core import expect_error


def test(report_path=None):
    results = []
    with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'defaults.json'):
        folder = Path(directory)
        p = Project(folder / 'synthetic.db')
        candidates = []
        try:
            layouts = [
                ('银行流水A', ['交易日期', '对方户名', '对方账号', '收入金额', '支出金额', '摘要'],
                 [datetime(2026, 12, 10), '河北雄峰科技有限公司', '6222123456789012345', 123456.78, 0, '收到货款']),
                ('银行流水B', ['日期', '交易对象', '对手方代码', '余额', '凭证号'],
                 [datetime(2026, 12, 10), '北京示例贸易有限公司', '12345678', 12345678, '12345678']),
                ('进销项明细', ['开票日期', '销方名称', '纳税人识别号', '发票代码', '发票号码', '价税合计'],
                 [datetime(2026, 12, 10), '河北雄峰科技有限公司', '91130100MA1234567X', '012345678901', '123456', 123456]),
                ('凭证明细', ['日期', '科目', '凭证号', '借方金额', '贷方金额', '摘要', '校验公式'],
                 [datetime(2026, 12, 10), '银行存款', '00012345', 1000.5, 0, '支付给河北雄峰科技有限公司货款', '=D2-E2']),
            ]
            config = rules.preset()
            config['headers']['企业'] = ['交易对象']
            config['headers']['账号'] = ['对手方代码']
            p.set_rules(config)
            for index, (name, headers, values) in enumerate(layouts):
                source = folder / f'case{index}.xlsx'
                book = Workbook()
                sheet = book.active
                sheet.title = name
                sheet.append(headers)
                sheet.append(values)
                sheet.freeze_panes = 'A2'
                book.save(source)
                book.close()
                original_hash = digest(source)
                found = scan(p, records(source, p.rules))
                for item in found:
                    item.approved = True  # Simulate reviewer confirmation of known synthetic fixtures.
                p.save_review(found, name)
                candidates.extend(found)
                details = {}
                target = folder / f'masked{index}.xlsx'
                export_file(p, source, target, details=details)
                assert details['validation']['status'] == 'passed'
                assert details['validation']['numeric_cells_preserved'] >= 1
                assert details['validation']['date_cells_preserved'] == 1
                assert digest(source) == original_hash
                restored = folder / f'restored{index}.xlsx'
                export_file(p, target, restored, reverse=True)
                assert digest(restored) == original_hash
                results.append({'case': name, 'status': 'passed', **details})

            # A long unlabelled number needs explicit review; only its reviewed location changes.
            bare = folder / 'bare.xlsx'
            book = Workbook()
            book.active.append(['辅助字段', '金额'])
            book.active.append([123456789012345, 123456789012345])
            book.save(bare)
            book.close()
            found = scan(p, records(bare, p.rules))
            assert any(not item.approved for item in found)
            for item in found:
                item.approved = True
            p.save_review(found, 'bare')
            export_file(p, bare, folder / 'bare-masked.xlsx')
            checked = load_workbook(folder / 'bare-masked.xlsx')
            assert '〔账号' in checked.active['A2'].value
            assert checked.active['B2'].value == 123456789012345
            checked.close()
            results.append({'case': '无表头长号码须审核，金额列同值保持', 'status': 'passed'})

            # Protect numeric formula constants even if those digits are also a known account.
            formula = folder / 'formula.xlsx'
            book = Workbook()
            book.active.append(['说明', '校验公式'])
            book.active.append(['核对', '=123456789012345+1'])
            book.save(formula)
            book.close()
            export_file(p, formula, folder / 'formula-masked.xlsx')
            checked = load_workbook(folder / 'formula-masked.xlsx')
            assert checked.active['B2'].value == '=123456789012345+1'
            checked.close()
            results.append({'case': '公式数字常量保持', 'status': 'passed'})

            # Tamper with an output amount inside the transform: validation must stop final output.
            source = folder / 'case0.xlsx'
            real_transform = files.transform_xlsx

            def corrupt(*args, **kwargs):
                count = real_transform(*args, **kwargs)
                book = load_workbook(args[2])
                book.active['D2'] = 0
                book.save(args[2])
                book.close()
                return count
            blocked = folder / 'must-not-exist.xlsx'
            with patch('files.transform_xlsx', side_effect=corrupt):
                expect_error(lambda: export_file(p, source, blocked), 'changed amount must block final output')
            assert not blocked.exists()
            results.append({'case': '注入金额变更被阻止，无最终文件', 'status': 'passed'})

            other = Project(folder / 'wrong.db')
            try:
                expect_error(lambda: export_file(other, folder / 'masked0.xlsx', folder / 'wrong-restore.xlsx', reverse=True), 'wrong project must block file restoration')
                assert not (folder / 'wrong-restore.xlsx').exists()
            finally:
                other.db.close()
            results.append({'case': '错误客户项目无法还原', 'status': 'passed'})

            binary = folder / 'image.xlsx'
            with zipfile.ZipFile(source) as before, zipfile.ZipFile(binary, 'w') as after:
                for info in before.infolist():
                    after.writestr(info, before.read(info.filename))
                after.writestr('xl/media/image1.png', b'synthetic')
            expect_error(lambda: list(records(binary, p.rules)), 'image must be reported as unchecked')
            results.append({'case': '图片内容被拦截，未声称完成脱敏', 'status': 'passed'})
            cache = folder / 'cache.xlsx'
            company_cache = b'<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:strCache><c:pt idx="0"><c:v>' + '河北雄峰科技有限公司'.encode() + b'</c:v></c:pt></c:strCache></c:chartSpace>'
            with zipfile.ZipFile(source) as before, zipfile.ZipFile(cache, 'w') as after:
                for info in before.infolist():
                    after.writestr(info, before.read(info.filename))
                after.writestr('xl/charts/chart1.xml', company_cache)
            export_file(p, cache, folder / 'cache-masked.xlsx')
            with zipfile.ZipFile(folder / 'cache-masked.xlsx') as archive:
                assert '河北雄峰科技有限公司'.encode() not in archive.read('xl/charts/chart1.xml')
            results.append({'case': '图表缓存中的公司名称同步替换', 'status': 'passed'})
            local = write_report(p, results, candidates, 'acceptance')
            report_text = local.read_text(encoding='utf-8')
            assert '河北雄峰科技有限公司' not in report_text
            assert '6222123456789012345' not in report_text
        finally:
            p.db.close()
    report = {'dataset': '全部为虚构模拟资料', 'status': 'passed', 'cases': results,
              'limits': ['模拟审核不代表自动识别准确率。', '尚无真实客户样本验收。', 'XLS/Excel转换、PDF/图片不在此次通过范围。']}
    if report_path:
        Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'PASS: {len(results)} synthetic financial acceptance cases; report privacy; exact restoration; integrity guard')


if __name__ == '__main__':
    import sys
    test(sys.argv[1] if len(sys.argv) > 1 else None)
