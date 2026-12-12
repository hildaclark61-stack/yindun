"""Small desktop check for menu routing and bundled offline documentation."""
from unittest.mock import patch
from tkinterdnd2 import TkinterDnD
from app import App
import help_ui
from version import VERSION, AUTHOR, CONTACT, NAME


def test():
    root = TkinterDnD.Tk()
    root.withdraw()
    try:
        app = App(root)
        assert VERSION in root.title()
        assert NAME == '大白不白' and NAME in root.title()
        with patch.object(app, 'open') as opened, patch.object(app, 'create') as created:
            app.project_button.invoke()
            opened.assert_called_once()
            app.new_project_button.invoke()
            created.assert_called_once()
        assert list(app.menus) == ['客户项目', '脱敏', '还原', '记录', '设置', '工具', '帮助']
        assert [app.menus['帮助'].entrycget(i, 'label') for i in range(7)] == ['快速入门', '使用说明', '使用须知与免责声明', '更新说明', '联系我们', '开源许可', '关于软件']
        with patch.object(help_ui, 'show_text', return_value=None) as show:
            for i in range(7):
                app.menus['帮助'].invoke(i)
            assert show.call_count == 7
            assert all(call.args[2].strip() for call in show.call_args_list)
            assert '100%' in show.call_args_list[2].args[2]
            assert AUTHOR in show.call_args_list[4].args[2]
            assert CONTACT in show.call_args_list[4].args[2]
            assert AUTHOR in show.call_args_list[6].args[2]
            assert CONTACT in show.call_args_list[6].args[2]
            assert VERSION in show.call_args_list[6].args[2]
            assert NAME in show.call_args_list[6].args[2]
        app.menus['还原'].invoke(1)
        assert '粘贴' in app.status.get()
        window = help_ui.document(root, '快速入门', 'QUICKSTART.txt')
        root.update_idletasks()
        assert window.winfo_exists()
        window.destroy()
        print('PASS: menu order, help routes, offline documents, about/contact, text focus')
    finally:
        root.destroy()


if __name__ == '__main__':
    test()
