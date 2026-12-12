"""Offline help shared by source and packaged desktop app."""
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk

from version import NAME, DISPLAY_VERSION, RELEASE_DATE, AUTHOR, CONTACT
import admin_regions


def resource_path(name):
    home = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
    return home / name


def show_text(parent, title, text):
    window = tk.Toplevel(parent)
    window.title(title)
    window.geometry('820x580')
    window.minsize(540, 360)
    frame = ttk.Frame(window, padding=12)
    frame.pack(fill='both', expand=True)
    body = tk.Text(frame, wrap='word', padx=12, pady=12)
    scroll = ttk.Scrollbar(frame, orient='vertical', command=body.yview)
    body.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right', fill='y')
    body.pack(fill='both', expand=True)
    body.insert('1.0', text)
    body.configure(state='disabled')
    ttk.Button(window, text='关闭', command=window.destroy).pack(pady=8)
    return window


def document(parent, title, filename):
    return show_text(parent, title, resource_path(filename).read_text(encoding='utf-8-sig'))


def about(parent):
    regions = admin_regions.description()
    return show_text(parent, '关于软件', f'{NAME}\n版本：{DISPLAY_VERSION}\n发布日期：{RELEASE_DATE}\n\n作者：{AUTHOR}\n联系方式：{CONTACT}\n\n用于本地资料识别、脱敏、还原与操作记录查询。\n识别和替换使用 Microsoft Presidio、spaCy 及中文模型等开源组件。\n组件来源与许可请查看“帮助 → 开源许可”。\n\n行政区划词库：{regions["snapshot"]}\n{regions["coverage"]}\n详见随包 ADMIN_REGIONS_SOURCE.md。\n\n此版为预览版。识别可能存在误报、漏检，请按审核提示核对。\n映射库和操作记录包含原值，当前未加密，请妥善保管。')


def contact(parent):
    return show_text(parent, '联系我们', f'作者：{AUTHOR}\n{CONTACT}\n\n可选中文字后按 Ctrl+C 复制。\n\n反馈问题时可提供：软件版本、操作步骤、错误提示和预期结果。\n请勿直接发送客户原件、映射库或包含真实信息的历史明细；先制作不含真实信息的复现样例。')
