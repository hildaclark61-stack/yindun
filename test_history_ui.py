import tempfile
from pathlib import Path
from unittest.mock import patch
from tkinterdnd2 import TkinterDnD
from app import App
from core import scan
from history_ui import HistoryDialog, RestoreDialog
from test_core import expect_error
import audit
import rules


def test():
    root = TkinterDnD.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'default.json'):
            folder = Path(directory)
            app = App(root)
            app.select(folder / 'client.db')
            try:
                config = rules.preset()
                config['ner_enabled'] = False
                app.project.set_rules(config)
                company = '河北示例甲科技有限公司'
                items = scan(app.project, [('test', 'cell', company, '')])
                for item in items:
                    item.approved = True
                app.project.save_review(items, 'ui-test')
                token = app.project.substitute(company)[0]
                app.text.insert('1.0', '分析：' + token)
                app.restore_text()
                assert app.text.get('1.0', 'end-1c') == '分析：' + company
                assert '未比原文' in app.status.get()
                history = HistoryDialog(root, app.project)
                history.action.set('文字还原')
                history.keyword.set(company)
                history.reset()
                rows = history.operations.get_children()
                assert rows
                history.operations.selection_set(rows[0])
                history.select()
                assert history.items.get_children()
                assert 'token_check' in history.summary.get('1.0', 'end')
                history.only_differences.set(True)
                history.reset_items()
                assert not history.items.get_children()
                history.window.destroy()
                root.update_idletasks()
                bad = '未知〔企业99999999@000000000000〕'
                app.text.delete('1.0', 'end')
                app.text.insert('1.0', bad)
                expect_error(app.restore_text, 'UI failure must preserve input')
                assert app.text.get('1.0', 'end-1c') == bad
                assert audit.search(app.project, action='restore_text', status='failed')

                source = folder / 'masked.csv'
                source.write_text('公司\n' + token, encoding='utf-8')
                original = folder / 'original.csv'
                original.write_text('公司\n' + company, encoding='utf-8')
                submitted = []
                dialog = RestoreDialog(root, app.project, (str(source),), submitted.append)
                dialog.tree.selection_set('0')
                with patch('history_ui.filedialog.askopenfilename', return_value=str(original)):
                    dialog.choose()
                dialog.start()
                assert submitted == [{str(source.resolve()): str(original)}]

                # Buffered rows and full JSON export must not truncate at the UI's 300-row page.
                op = audit.Operation(app.project, 'review')
                for i in range(505):
                    op.item(f'行{i}', str(i), str(i + 1), action='synthetic')
                op.finish('succeeded', 'synthetic pagination check')
                assert len(audit.detail(app.project, op.id)[1]) == 300
                assert len(audit.detail(app.project, op.id, offset=300)[1]) == 205
                audit.export_detail(app.project, op.id, folder / 'full.json')
                import json
                assert len(json.loads((folder / 'full.json').read_text(encoding='utf-8'))['items']) == 505
            finally:
                app.project.db.close()
    finally:
        root.destroy()
    print('PASS: history filters/detail/differences; paste success/failure logs; explicit reference dialog; 505-row paging/export')


if __name__ == '__main__':
    test()
