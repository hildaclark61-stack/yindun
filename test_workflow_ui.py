"""Check file removal invalidation, review filtering and export eligibility."""
import tempfile
from pathlib import Path
from unittest.mock import patch
from tkinterdnd2 import TkinterDnD
from app import App
import rules


def test():
    root = TkinterDnD.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'defaults.json'):
            folder = Path(directory)
            app = App(root)
            app.select(folder / 'client.db')
            try:
                settings = rules.preset()
                settings['ner_enabled'] = False
                app.selectors['职业'].set('法律')
                app.change_profile('职业')
                assert app.project.rules['template'] == '合同审查'
                assert rules.strength(app.project.rules) == '加强脱敏'
                app.selectors['强度'].set('核对优先')
                app.change_profile('强度')
                assert rules.strength(app.project.rules) == '核对优先'
                app.project.set_rules(settings)
                app.sync_profile()
                app.background = lambda job, done: done(job())
                first, second, broken = [folder / n for n in ('甲.csv', '乙.csv', '坏文件.xlsx')]
                first.write_text('公司名称\n河北示例甲科技有限公司\n', encoding='utf-8')
                second.write_text('公司名称\n河北示例乙科技有限公司\n', encoding='utf-8')
                broken.write_bytes(b'broken workbook')
                app.analyze((str(first), str(second), str(broken)))
                assert len(app.file_tree.get_children()) == 3
                assert len(app.scan_failures) == 1
                assert app.file_tree.item('2', 'tags') == ('failed',)
                for item in app.candidates:
                    item.approved = False
                app.refresh()
                assert len(app.tree.get_children()) == 2
                assert app.export_button.instate(['disabled'])
                app.search_text.set('示例乙')
                app.refresh()
                assert app.tree.get_children() == ('1',)
                app.select_rows(app.tree)
                assert app.tree.selection() == ('1',)
                assert app.export_button.instate(['disabled'])  # Hidden pending items still gate export.
                app.clear_search()
                assert len(app.tree.get_children()) == 2
                app.select_rows(app.tree)
                assert len(app.tree.selection()) == 2
                app.context()
                assert '2 项' in app.review_selection_label.get()
                assert '2 项' in app.review_buttons['接受选中项'].cget('text')
                app.toggle_all_reviews()
                assert not app.tree.selection()
                app.toggle_all_reviews()
                assert len(app.tree.selection()) == 2
                assert app.tree.item('0', 'text') == '☑'
                assert app.preview_text.get('1.0', 'end').strip()
                assert app.inspector['original'].get() == app.candidates[0].original
                assert app.detail.tag_ranges('sensitive')
                assert app.inspector['replacement'].get() == app.candidates[0].replacement
                assert app.inspector['source'].get()
                assert len(app.nav_buttons) == 4
                root.deiconify()
                root.update()
                app.tree.selection_remove(app.tree.selection())
                root.update()
                for row in ('0', '1'):
                    _, y, _, height = app.tree.bbox(row)
                    app.tree.event_generate('<Button-1>', x=12, y=y + height // 2)
                    root.update()
                assert set(app.tree.selection()) == {'0', '1'}  # Checkbox clicks do not need Ctrl.
                root.withdraw()
                app.accept()
                assert all(c.approved for c in app.candidates) and not app.tree.get_children()
                for item in app.candidates:
                    item.approved = False
                app.refresh()
                app.tree.selection_set('0')
                app.accept()
                assert app.tree.get_children() == ('1',) and app.tree.selection() == ('1',)
                item = app.candidates[1]
                with patch('app.simpledialog.askstring', side_effect=[item.kind, item.original, item.replacement]):
                    app.edit()
                assert not item.approved and app.tree.get_children() == ('1',)
                with patch('app.messagebox.askyesno', return_value=True):
                    app.exclude()
                assert not app.tree.get_children() and app.export_button.instate(['!disabled'])
                app.review_filter.set('全部')
                app.refresh()
                assert len(app.tree.get_children()) == 2
                app.review_filter.set('已排除')
                app.refresh()
                assert app.tree.get_children() == ('1',)
                app.select_rows(app.file_tree)
                assert len(app.file_tree.selection()) == 3
                app.file_context()
                assert '3 个文件' in app.remove_button.cget('text')
                app.file_tree.selection_remove('1')
                assert set(app.file_tree.selection()) == {'0', '2'}
                app.remove_files()
                assert app.paths == (str(second.resolve()),) and not app.scan_failures, (app.paths, second, app.scan_failures)
                assert len(app.candidates) == 1 and '乙' in app.candidates[0].original
                assert all(e[0] == str(second.resolve()) for c in app.candidates for e in c.evidence)
                assert app.review_filter.get() == '待审核'
                app.focus_restore_text()
                assert app.pages.select() == str(app.restore_page)
                app.clear_batch()
                assert not app.paths and not app.candidates and not app.hashes and not app.file_tree.get_children()
                assert app.export_button.instate(['disabled'])
                assert first.is_file() and second.is_file() and broken.is_file()
                app.pages.select(app.mask_page)
                root.state('normal')
                root.geometry('900x650')
                root.deiconify()
                root.update()
                assert app.tree.winfo_height() >= 80
                app.toggle_sidebar()
                root.update()
                assert str(app.sidebar) not in app.workspace.panes()
                app.toggle_sidebar()
                root.update()
                assert str(app.sidebar) in app.workspace.panes()
                before = app.workspace.sashpos(1)
                app.workspace.sashpos(1, max(100, before - 30))
                root.update()
                assert app.workspace.sashpos(1) != before
                assert app.detail_area.winfo_rootx() > app.review_area.winfo_rootx() > app.sidebar.winfo_rootx()
                assert app.detail.winfo_rooty() < app.preview_text.winfo_rooty()
                assert app.export_button.winfo_rooty() + app.export_button.winfo_height() <= root.winfo_rooty() + root.winfo_height()
                original_scaling = root.tk.call('tk', 'scaling')
                root.tk.call('tk', 'scaling', 2.0)
                root.geometry('900x560')
                root.update()
                assert app.export_button.winfo_ismapped()
                assert app.new_project_button.winfo_ismapped()
                assert app.new_project_button.winfo_rootx() + app.new_project_button.winfo_width() <= root.winfo_rootx() + root.winfo_width()
                assert app.export_button.winfo_rooty() + app.export_button.winfo_height() <= root.winfo_rooty() + root.winfo_height()
                root.tk.call('tk', 'scaling', original_scaling)
                assert not hasattr(app, 'progress')
                root.withdraw()
                root.update_idletasks()
                print('PASS: file list/failures, multi-remove/rescan, no removed evidence, review filters/counts/next, edit requires accept, export guard, restore page, clear preserves originals')
            finally:
                app.project.db.close()
    finally:
        root.destroy()


if __name__ == '__main__':
    test()
