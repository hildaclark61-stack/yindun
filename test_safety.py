"""Regression checks for exclusion overlap, edited sources and damaged restore markers."""
import tempfile
from pathlib import Path
from unittest.mock import patch
from core import Project, Candidate, scan
from restoration import restore_text
from files import export_file
from validation import check_company_residuals
from test_core import expect_error
import rules


def test():
    with tempfile.TemporaryDirectory() as directory:
        project = Project(Path(directory) / 'test.db')
        try:
            config = rules.preset()
            config['ner_enabled'] = False
            project.set_rules(config)
            name = '河北第一有限公司'
            items = scan(project, [('demo', 'A1', name, '公司名称'), ('demo', 'B1', '收到第一货款', '摘要')])
            for item in items:
                item.approved = True
                if item.original == '第一':
                    item.replacement = ''
            project.save_review(items, 'test')
            masked, hits = project.substitute('收到' + name + '支付的货款，另有第一项目')
            assert hits == 1 and name not in masked and '另有第一项目' in masked
            assert project.substitute(masked, reverse=True)[0] == '收到' + name + '支付的货款，另有第一项目'
            token = project.substitute(name)[0]
            residual = Path(directory) / 'residual.txt'
            residual.write_text(name, encoding='utf-8')
            expect_error(lambda: check_company_residuals(project, residual), 'independent company residue check must block')
            target = Path(directory) / 'missed-output.txt'
            with patch.object(project, 'substitute', side_effect=lambda text, **kwargs: (text, 0)):
                expect_error(lambda: export_file(project, residual, target), 'independent check must catch even a broken replacement engine')
                assert not target.exists()
            residual.write_text(token, encoding='utf-8')
            assert check_company_residuals(project, residual)['status'] == 'passed'
            source = Path(directory) / 'masked.txt'
            source.write_text(token, encoding='utf-8')
            with patch.object(project, 'entries', return_value=[('企业', name, token), ('企业', '河北第衣有限公司', token)]):
                expect_error(lambda: restore_text(project, token), 'conflicting text mapping must block')
                target = Path(directory) / 'conflict.txt'
                expect_error(lambda: export_file(project, source, target, reverse=True), 'conflicting file mapping must block')
                assert not target.exists()
            for broken in (token.replace('〕', ''), token.replace('〔', ''), token.replace('00000001', '0001')):
                expect_error(lambda: restore_text(project, broken), 'damaged markers must block')
                assert project.db.execute("SELECT count(*) FROM operation_items WHERE kind='代号异常'").fetchone()[0] > 0
                source.write_text(broken, encoding='utf-8')
                target = Path(directory) / 'broken-output.txt'
                expect_error(lambda: export_file(project, source, target, reverse=True), 'damaged file marker must block')
                assert not target.exists()
            bad = Candidate('企业', '河北不存在有限公司', project.render('河北不存在有限公司', '企业', 99), approved=True,
                            evidence=[('demo', 'A1', name)])
            expect_error(lambda: project.save_review([bad], 'bad-edit'), 'edited original must exist in every source')
            assert not any(original == bad.original for _, original, _ in project.entries())
        finally:
            project.db.close()
    print('PASS: excluded alias does not hide full name, damaged markers block, edited original is source-checked')


if __name__ == '__main__':
    test()
