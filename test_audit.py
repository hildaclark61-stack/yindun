import json
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
import audit
import rules
from core import Project, scan, digest
from files import export_file, records, xml, Q
from restoration import restore_text
from test_core import expect_error


def test(report_path=None):
    checks = []
    with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'defaults.json'):
        folder = Path(directory)
        p = Project(folder / 'client.db')
        try:
            config = rules.preset()
            config['ner_enabled'] = False
            p.set_rules(config)
            source = folder / 'source.xlsx'
            company, account = '河北示例甲科技有限公司', '6222123456789012345'
            book = Workbook()
            book.active.title = '流水'
            book.active.append(['公司名称', '银行账号', '金额', '日期', '校验公式'])
            book.active.append([company, account, 100.25, datetime(2026, 12, 10), '=C2*2'])
            book.active['A2'].comment = Comment(company, company)
            book.save(source)
            book.close()
            original_hash = digest(source)
            candidates = scan(p, records(source, p.rules))
            for item in candidates:
                item.approved = True
            p.save_review(candidates, 'batch-audit')
            masked, details = folder / 'masked.xlsx', {}
            export_file(p, source, masked, details=details, batch_id='batch-audit')
            mask_id = details['operation_id']
            op, items = audit.detail(p, mask_id)
            assert op['status'] == 'succeeded' and op['source_hash'] == original_hash
            assert any(i['location'] == '流水!A2' and i['before'] == company and i['applied'] for i in items)
            assert all(i['action'] == 'replace' and i['applied'] for i in items)
            assert audit.search(p, account, action='mask_file')
            checks.append('脱敏逐位置记录、时间、规则快照、源/输出哈希及搜索')

            excluded = [next(c for c in candidates if c.original == company)]
            audit.review(p, excluded, 'exclude', 'batch-audit')
            review_id = audit.search(p, action='review')[0][0]
            _, review_rows = audit.detail(p, review_id)
            assert review_rows and all(i['action'] == 'exclude' for i in review_rows)
            assert all(i['before'] == company and i['after'] == '' for i in review_rows)
            checks.append('逐项排除记录独立于文件成功记录')

            exact, exact_details = folder / 'exact.xlsx', {}
            count = export_file(p, masked, exact, reverse=True, details=exact_details)
            assert count > 0 and digest(exact) == original_hash
            assert exact_details['comparison']['status'] == 'exact_match'
            op, items = audit.detail(p, exact_details['operation_id'])
            assert op['status'] == 'succeeded' and any(i['action'] == 'restore_from_original' and i['applied'] for i in items)
            assert any('comments' in i['location'] and i['after'] == company for i in items)
            checks.append('原件副本还原记录逐项变化并验证整文件哈希')

            ai_path = folder / 'ai-edited.xlsx'
            book = load_workbook(masked)
            book.active['C2'] = 999.75
            book.active['D2'] = datetime(2026, 12, 11)
            book.active['E2'] = '=C2*3'
            book.active.append([book.active['A2'].value, book.active['B2'].value, 25, datetime(2026, 12, 12), '=C3*2'])
            book.save(ai_path)
            book.close()
            ai_output, ai_details = folder / 'ai-restored.xlsx', {}
            export_file(p, ai_path, ai_output, reverse=True, reference=source, details=ai_details)
            comparison = ai_details['comparison']
            assert ai_details['history_status'] == 'with_differences'
            assert comparison['counts']['numeric'] and comparison['counts']['date'] and comparison['counts']['formula'] and comparison['counts']['structure']
            op, items = audit.detail(p, ai_details['operation_id'])
            assert op['status'] == 'with_differences'
            assert any(i['action'] == 'difference' and i['kind'] == '公式' for i in items)
            checked = load_workbook(ai_output)
            assert checked.active['A2'].value == company and checked.active['C2'].value == 999.75
            checked.close()
            checks.append('AI金额、日期、公式及新增行差异均记录，保留AI修改且不称完全还原')
            import files
            real_transform = files.transform_xlsx
            def corrupt_restore(*args, **kwargs):
                count = real_transform(*args, **kwargs)
                book = load_workbook(args[2])
                book.active['C2'] = 777
                book.save(args[2])
                book.close()
                return count
            with patch('files.transform_xlsx', side_effect=corrupt_restore):
                expect_error(lambda: export_file(p, ai_path, folder / 'must-not-exist.xlsx', reverse=True, reference=source), 'restore algorithm must preserve unrelated input amounts')
            assert not (folder / 'must-not-exist.xlsx').exists()
            failed_id = audit.search(p, action='restore_file', status='failed')[0][0]
            _, attempted = audit.detail(p, failed_id)
            assert attempted and all(not row['applied'] for row in attempted)
            checks.append('注入还原算法改写金额被拦截，尝试明细不标为完成')
            format_path = folder / 'ai-format.xlsx'
            book = load_workbook(masked)
            book.active.row_dimensions[2].height = 42
            book.active.column_dimensions['C'].width = 30
            book.save(format_path)
            book.close()
            format_details = {}
            export_file(p, format_path, folder / 'format-restored.xlsx', reverse=True, reference=source, details=format_details)
            assert format_details['comparison']['changed_format_parts']
            assert format_details['history_status'] == 'with_differences'
            checks.append('仅行高列宽等格式结构变化也进入差异提示')

            # A surviving artifact ID links an edited file to its original, without discarding AI edits.
            preserved = folder / 'ai-marker.xlsx'
            with zipfile.ZipFile(masked) as before, zipfile.ZipFile(preserved, 'w') as after:
                after.comment = before.comment
                for info in before.infolist():
                    data = before.read(info.filename)
                    if info.filename == 'xl/worksheets/sheet1.xml':
                        root = xml(data)
                        root.find('.//' + Q + 'c[@r="C2"]/' + Q + 'v').text = '300'
                        from lxml import etree as ET
                        data = ET.tostring(root)
                    after.writestr(info, data)
            marker_details = {}
            export_file(p, preserved, folder / 'marker-restored.xlsx', reverse=True, details=marker_details)
            assert marker_details['restore_mode'] == 'mapping'
            assert marker_details['comparison']['status'] == 'differences'
            assert marker_details['comparison']['reference']['trusted_original']
            checks.append('保留文件标识时自动关联原件，编辑文件仍走映射还原')

            moved = folder / 'moved-original.xlsx'
            source.rename(moved)
            no_ref_details = {}
            export_file(p, masked, folder / 'no-ref.xlsx', reverse=True, details=no_ref_details)
            assert no_ref_details['history_status'] == 'unverified'
            assert no_ref_details['validation']['status'] == 'passed'
            moved_details = {}
            export_file(p, masked, folder / 'moved-restore.xlsx', reverse=True, reference=moved, details=moved_details)
            assert moved_details['comparison']['status'] == 'exact_match'
            checks.append('原件缺失明确未比对；指定移动后的原件可恢复哈希核验')

            token = next(new for kind, old, new in p.entries() if old == company)
            output, count, text_id = restore_text(p, '分析：' + token + '应收100元。')
            assert company in output and count == 1
            op, items = audit.detail(p, text_id)
            assert op['status'] == 'unverified' and op['source_hash'] and op['target_hash']
            assert op['details']['token_check'] == 'passed' and op['details']['baseline_check'] == 'no_reference'
            assert len(items) == 1 and items[0]['before'] == token and items[0]['after'] == company
            checks.append('粘贴文字逐项日志、哈希和非代号文字保持核对')

            other = Project(folder / 'other.db')
            try:
                expect_error(lambda: restore_text(other, token), 'wrong project must log failed text restoration')
                failed_id = audit.search(other, action='restore_text', status='failed')[0][0]
                _, failures = audit.detail(other, failed_id)
                assert failures and all(not r['applied'] for r in failures)
                expect_error(lambda: export_file(other, masked, folder / 'wrong.xlsx', reverse=True), 'wrong project file must log failure')
                assert audit.search(other, action='restore_file', status='failed')
                assert not (folder / 'wrong.xlsx').exists()
            finally:
                other.db.close()
            checks.append('错误项目的文字/文件还原均记录失败，无假成功、无输出')

            exported = folder / 'operation.json'
            audit.export_detail(p, ai_details['operation_id'], exported)
            payload = json.loads(exported.read_text(encoding='utf-8'))
            assert payload['operation']['id'] == ai_details['operation_id'] and payload['items']
            checks.append('完整明细导出含操作、差异和类型信息')

            csv_text = '公司名称,银行账号\n' + company + ',' + account + '\n'
            csv_a, csv_b = folder / 'a.csv', folder / 'b.csv'
            csv_a.write_bytes(csv_text.encode('utf-8'))
            csv_b.write_bytes(b'\xef\xbb\xbf' + csv_text.replace('\n', '\r\n').encode('utf-8'))
            mask_a, mask_b = folder / 'masked-a.csv', folder / 'masked-b.csv'
            export_file(p, csv_a, mask_a)
            export_file(p, csv_b, mask_b)
            assert digest(mask_a) == digest(mask_b) and digest(csv_a) != digest(csv_b)
            matched = {}
            export_file(p, mask_a, folder / 'a-exact.csv', reverse=True, details=matched)
            assert digest(folder / 'a-exact.csv') == digest(csv_a)
            renamed = folder / 'renamed.csv'
            mask_a.rename(renamed)
            ambiguous = {}
            export_file(p, renamed, folder / 'ambiguous.csv', reverse=True, details=ambiguous)
            assert ambiguous['history_status'] == 'unverified'
            assert ambiguous['comparison']['reference']['ambiguous']
            selected = {}
            export_file(p, renamed, folder / 'selected.csv', reverse=True, reference=csv_a, details=selected)
            assert digest(folder / 'selected.csv') == digest(csv_a)
            assert selected['comparison']['status'] == 'selected_reference_exact'
            checks.append('同哈希CSV版本按操作绑定；来源不明确时不自动选原件，人工指定保留归属说明')

            reports = folder / 'client_reports'
            reports.mkdir(exist_ok=True)
            (reports / 'old.json').write_text(json.dumps({'schema': 1, 'project_id': p.project_id, 'time_utc': '2026-12-10T00:00:00+00:00', 'operation': 'mask', 'files': []}), encoding='utf-8')
            with p.db:
                p.db.execute('INSERT INTO files VALUES (?,?,?,?)', ('f' * 64, str(moved), original_hash, 'mask'))
            assert audit.import_legacy(p) == 2 and audit.import_legacy(p) == 0
            legacy_id = audit.search(p, action='legacy_report')[0][0]
            legacy, rows = audit.detail(p, legacy_id)
            assert legacy['status'] == 'legacy' and not rows
            index, rows = audit.detail(p, 'legacy-index-' + 'f' * 64)
            assert index['started'] == '' and not rows
            checks.append('旧报告去重导入且不伪造逐项历史')
        finally:
            p.db.close()
    if report_path:
        Path(report_path).write_text(json.dumps({'dataset': '人工生成演示文件', 'status': 'passed', 'checks': checks,
            'limits': ['历史是普通本地SQLite记录，不是防篡改审计。', 'AI分析语义、公式计算结果及视觉排版不能由这些检查证明。']}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'PASS: {len(checks)} audit/restoration acceptance checks')


if __name__ == '__main__':
    import sys
    test(sys.argv[1] if len(sys.argv) > 1 else None)
