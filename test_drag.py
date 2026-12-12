"""Exercise Tcl drop dispatch and the real batch scan, with no external files."""
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tkinterdnd2 import COPY, REFUSE_DROP, TkinterDnD
from app import App


def test():
    root = TkinterDnD.Tk()
    root.withdraw()
    app = App(root)
    try:
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            app.select(folder / 'test.db')
            try:
                first = folder / '中文 流水.csv'
                second = folder / 'another file.txt'
                first.write_text('公司名称,银行账号\n河北雄峰科技有限公司,123456\n', encoding='utf-8-sig')
                second.write_text('北京雄峰科技有限公司', encoding='utf-8')
                # Native TkDnD sends this exact Tcl-list format, including braces for spaces.
                payload = root.tk.call('list', str(first), str(second), str(first))
                if not isinstance(payload, str):
                    payload = root.tk.call('format', '%s', payload)
                errors = []
                with patch('app.messagebox.showerror', side_effect=lambda *args: errors.append(args)):
                    assert app.on_drop(SimpleNamespace(data=payload)) == COPY
                    assert app.on_drop(SimpleNamespace(data=payload)) == REFUSE_DROP  # Busy guard.
                    deadline = time.monotonic() + 20
                    while app.busy and time.monotonic() < deadline:
                        root.update()
                        time.sleep(0.02)
                    assert not app.busy and not errors, errors
                    assert app.paths == (str(first.resolve()), str(second.resolve()))
                    assert {'河北雄峰科技有限公司', '北京雄峰科技有限公司', '123456'} <= {c.original for c in app.candidates}
                    old_paths = app.paths
                    bad = folder / 'unsupported.docx'
                    bad.write_bytes(b'unsupported format')
                    invalid = root.tk.call('format', '%s', root.tk.call('list', str(bad)))
                    assert app.on_drop(SimpleNamespace(data=invalid)) == REFUSE_DROP
                    assert app.paths == old_paths and len(errors) == 1
                    directory = root.tk.call('format', '%s', root.tk.call('list', str(folder)))
                    assert app.on_drop(SimpleNamespace(data=directory)) == REFUSE_DROP
                    assert app.paths == old_paths and len(errors) == 2
                    app.project.db.close()
                    app.project = None
                    assert app.on_drop(SimpleNamespace(data=payload)) == REFUSE_DROP
                    assert len(errors) == 3
                    # The native Tcl extension and per-widget drop binding are loaded.
                    assert root.tk.call('package', 'present', 'tkdnd')
                    assert app.drop_zone.dnd_bind('<<Drop>>')
            finally:
                if app.project:
                    app.project.db.close()
    finally:
        root.destroy()
    print('PASS: native drag extension; Tcl multi-file paths; Chinese/spaces; dedup; batch scan; busy guard; unsupported file/folder; missing project')


if __name__ == '__main__':
    test()
