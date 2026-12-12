"""Offline, explicit first-use acknowledgement; no customer data in this record."""
from datetime import datetime, timezone
import hashlib
import json
import tkinter as tk
from tkinter import ttk, messagebox

import help_ui
import rules
from version import VERSION

EXPORT_REMINDER = '导出完成不代表全部敏感信息已清除，请复核后分享。'


def notice_text():
    return help_ui.resource_path('USAGE_NOTICE.md').read_text(encoding='utf-8-sig')


def state_path():
    return rules.DEFAULTS_PATH.parent / 'usage-notice.json'


def acknowledged(text):
    try:
        saved = json.loads(state_path().read_text(encoding='utf-8'))
        return isinstance(saved, dict) and saved.get('notice_sha256') == hashlib.sha256(text.encode()).hexdigest()
    except (OSError, ValueError):
        return False


def save_acknowledgement(text):
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'notice_sha256': hashlib.sha256(text.encode()).hexdigest(),
                                'software_version': VERSION,
                                'acknowledged_at': datetime.now(timezone.utc).isoformat()}), encoding='utf-8')


class NoticeDialog:
    def __init__(self, parent, text):
        self.text, self.accepted = text, False
        self.window = tk.Toplevel(parent)
        self.window.title('使用须知与免责声明 · 大白不白')
        self.window.geometry('760x580')
        self.window.minsize(520, 400)
        self.window.transient(parent)
        self.window.protocol('WM_DELETE_WINDOW', self.window.destroy)
        ttk.Label(self.window, text='关闭可返回首页体验示例。处理自己的资料前，请阅读并确认。', padding=12).pack(anchor='w')
        frame = ttk.Frame(self.window, padding=(12,0))
        frame.pack(fill='both', expand=True)
        body = tk.Text(frame, wrap='word', padx=12, pady=10, font=('Microsoft YaHei UI',10))
        scrollbar = ttk.Scrollbar(frame, command=body.yview)
        body.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        body.pack(side='left', fill='both', expand=True)
        body.insert('1.0', text)
        body.configure(state='disabled')
        footer = ttk.Frame(self.window, padding=12)
        footer.pack(fill='x')
        self.read = tk.BooleanVar(master=self.window, value=False)
        ttk.Checkbutton(footer, text='我已阅读，了解仍需人工复核', variable=self.read,
                        command=self.update_button).pack(anchor='w', pady=(0,8))
        self.continue_button = ttk.Button(footer, text='开始使用', state='disabled', command=self.confirm)
        self.continue_button.pack(side='right')
        self.later_button = ttk.Button(footer, text='稍后再看', command=self.window.destroy)
        self.later_button.pack(side='right', padx=8)
        self.window.grab_set()

    def update_button(self):
        self.continue_button.configure(state='normal' if self.read.get() else 'disabled')

    def confirm(self):
        if not self.read.get():
            return
        try:
            save_acknowledgement(self.text)
        except OSError as error:
            messagebox.showerror('确认未保存', str(error), parent=self.window)
            return
        self.accepted = True
        self.window.destroy()


def ensure_acknowledged(parent):
    try:
        text = notice_text()
    except OSError:
        messagebox.showerror('缺少使用说明', '无法读取 USAGE_NOTICE.md，请完整解压软件包后再启动。', parent=parent)
        return False
    if acknowledged(text):
        return True
    dialog = NoticeDialog(parent, text)
    parent.wait_window(dialog.window)
    return dialog.accepted
