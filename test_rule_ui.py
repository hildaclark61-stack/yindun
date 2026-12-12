import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from tkinterdnd2 import TkinterDnD
from app import App
from rule_editor import RuleEditor
from test_core import expect_error
import rules


def test():
    root = TkinterDnD.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'global.json'):
            folder = Path(directory)
            app = App(root)
            app.select(folder / 'client.db')
            try:
                data = folder / 'test.csv'
                data.write_text('公司名称,银行账号,金额\n河北雄峰科技有限公司,123456,123456\n', encoding='utf-8')
                errors = []
                with patch('app.messagebox.showerror', side_effect=lambda *args: errors.append(args)):
                    app.analyze((str(data),))
                    deadline = time.monotonic() + 20
                    while app.busy and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.02)
                assert not app.busy and not errors
                assert app.last_report.is_file()
                with patch('app.help_ui.show_text') as show:
                    app.open_report()
                    assert '建议模板' in show.call_args.args[2]
                before = app.project.entries()
                messages = []
                editor = RuleEditor(root, app.project, messages.append)
                root.update_idletasks()
                assert editor.collect() == app.project.rules
                editor.input.insert('1.0', '河北雄峰科技有限公司，账号：123456')
                editor.preview()
                assert '〔企业' in editor.output.get('1.0', 'end')
                assert app.project.entries() == before  # Preview never commits real mappings.
                editor.company_mode.set('核对优先 · HB第一KJ有限公司')
                editor.person_mode.set('部分保留 · 张J国')
                editor.enabled['姓名'].set(True)
                assert editor.collect()['company_mode'] == 'review'
                editor.company_mode.set('企业代号')
                editor.save_project()
                assert app.project.rules['person_mode'] == 'partial'
                assert messages and app.project.rules['company_mode'] == 'code'
                with patch('app.filedialog.askdirectory', side_effect=AssertionError('must reject before file dialogs')):
                    expect_error(app.export, 'changed rules must invalidate the analyzed batch')
            finally:
                app.project.db.close()
    finally:
        root.destroy()
    print('PASS: rule dialog; preview isolation; client save; analysis report; changed-rule export guard')


if __name__ == '__main__':
    test()
