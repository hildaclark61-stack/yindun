"""Page-level raster preview and manual rectangle correction."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from core import Candidate, TAG, digest
import audit
import visual_files as visual


class VisualReview:
    def __init__(self, app, paths):
        self.app, self.paths = app, paths
        self.window = tk.Toplevel(app.root)
        if app.root.winfo_viewable():
            self.window.transient(app.root)
        self.window.title('图片/PDF 逐页复核 · 大白不白')
        self.window.geometry('1100x760')
        self.window.minsize(800, 560)
        self.document = None
        self.page_index = 0
        self.zoom = 0
        self.mode = ''
        self.anchor = None
        bar = ttk.Frame(self.window, padding=8)
        bar.pack(fill='x')
        self.files = ttk.Combobox(bar, values=[Path(p).name for p in paths], state='readonly', width=40)
        self.files.pack(side='left')
        self.files.current(0)
        self.files.bind('<<ComboboxSelected>>', lambda event:self.run(self.load))
        self.page_choice = ttk.Combobox(bar, state='readonly', width=12)
        self.page_choice.pack(side='left', padx=6)
        self.page_choice.bind('<<ComboboxSelected>>', lambda event:self.run(self.change_page))
        self.preview = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text='显示实际替换效果', variable=self.preview, command=lambda:self.run(self.render)).pack(side='left')
        ttk.Button(bar, text='适应页面', command=lambda:self.set_zoom(0)).pack(side='right')
        ttk.Button(bar, text='100%', command=lambda:self.set_zoom(1)).pack(side='right', padx=5)
        ttk.Label(self.window, text='逐页检查漏检及边缘残留。选中区域后可重新框选；新增区域时填写原文。PDF 导出为图像型，丢弃文字层、附件、签名及表单。', wraplength=1000).pack(fill='x', padx=10, pady=5)
        area = ttk.Panedwindow(self.window, orient='horizontal')
        area.pack(fill='both', expand=True, padx=8)
        view = ttk.Frame(area)
        area.add(view, weight=4)
        view.rowconfigure(0, weight=1)
        view.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(view, background='#dfe4ed', highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        ys = ttk.Scrollbar(view, command=self.canvas.yview)
        xs = ttk.Scrollbar(view, orient='horizontal', command=self.canvas.xview)
        ys.grid(row=0, column=1, sticky='ns')
        xs.grid(row=1, column=0, sticky='ew')
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.canvas.bind('<ButtonPress-1>', self.press)
        self.canvas.bind('<B1-Motion>', self.drag)
        self.canvas.bind('<ButtonRelease-1>', lambda event:self.run(lambda:self.release(event)))
        self.canvas.bind('<MouseWheel>', lambda event:self.canvas.yview_scroll(-int(event.delta/120), 'units'))
        self.canvas.bind('<Configure>', self.resized)
        side = ttk.Frame(area, width=280)
        area.add(side, weight=1)
        ttk.Label(side, text='本页遮盖区域（点击定位）').pack(anchor='w', pady=5)
        self.regions = tk.Listbox(side, width=34, exportselection=False)
        self.regions.pack(fill='both', expand=True)
        self.regions.bind('<<ListboxSelect>>', lambda event:self.run(self.render_image))
        ttk.Button(side, text='重新框选选中区域', command=lambda:self.arm('adjust')).pack(fill='x', pady=5)
        ttk.Button(side, text='框选补充遗漏', command=lambda:self.arm('add')).pack(fill='x', pady=5)
        ttk.Label(side, text='重新框选只改变覆盖位置；修改原值或排除识别项请回主窗口操作。\n长代号会缩小显示，可切换100%放大检查。', wraplength=260).pack(fill='x', pady=8)
        footer = ttk.Frame(self.window, padding=8)
        footer.pack(fill='x')
        self.status = tk.StringVar()
        ttk.Label(footer, textvariable=self.status).pack(side='left', fill='x', expand=True)
        ttk.Button(footer, text='确认本页已复核', command=lambda:self.run(self.confirm)).pack(side='right', padx=5)
        ttk.Button(footer, text='关闭', command=self.window.destroy).pack(side='right')
        self.window.update_idletasks()
        self.run(self.load)
        self.window.after_idle(self.window.lift)

    def resized(self, event):
        if not self.zoom and hasattr(self,'current'):
            if getattr(self,'resize_job',None):
                self.window.after_cancel(self.resize_job)
            self.resize_job=self.window.after(80,lambda:self.run(self.render_image))

    def run(self, command):
        try:
            command()
        except Exception as error:
            messagebox.showerror('页面复核', str(error), parent=self.window)

    def load(self):
        self.path = self.paths[self.files.current()]
        self.document = visual.cached(self.app.project, self.path)
        if not self.document:
            raise ValueError('未找到本次识别记录，请重新导入。')
        self.page_choice.configure(values=[f'第{i+1}页' for i in range(len(self.document['pages']))])
        self.page_choice.current(0)
        self.page_index = 0
        self.render()

    def change_page(self):
        self.page_index = self.page_choice.current()
        self.render()

    def set_zoom(self, zoom):
        self.zoom = zoom
        self.run(self.render_image)

    def render(self):
        if digest(self.path) != self.document['hash']:
            raise ValueError('文件已变化，请关闭复核窗口后重新识别。')
        self.pages = visual.preview_plan(self.app.project, self.path, self.document, self.app.candidates)
        self.current = self.pages[self.page_index]
        selected = self.regions.curselection()
        self.regions.delete(0, 'end')
        for index, region in enumerate(self.current, 1):
            self.regions.insert('end', f'{index}. {region["before"]} → {region["after"]}')
        if self.current:
            self.regions.selection_set(min(selected[0] if selected else 0, len(self.current)-1))
        reviewed = sum(p['reviewed']==visual.signature(r) for p,r in zip(self.document['pages'],self.pages))
        state = '本页已复核' if self.document['pages'][self.page_index]['reviewed']==visual.signature(self.current) else '本页待复核'
        self.status.set(f'{state} · 本文件已复核 {reviewed}/{len(self.pages)} 页 · {len(self.current)}个区域')
        self.render_image()

    def render_image(self):
        from PIL import ImageTk
        image = visual.page_image(self.path, self.page_index)
        if self.preview.get():
            before = image
            image = visual.paint(before, self.current)
            before.close()
        self.scale = self.zoom or min((max(100,self.canvas.winfo_width())-20)/image.width, (max(100,self.canvas.winfo_height())-20)/image.height, 1)
        image.thumbnail((max(1,int(image.width*self.scale)), max(1,int(image.height*self.scale))))
        self.photo = ImageTk.PhotoImage(image, master=self.window)
        image.close()
        self.canvas.delete('all')
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo)
        self.canvas.configure(scrollregion=(0,0,self.photo.width(),self.photo.height()))
        selected = self.regions.curselection()
        for i, region in enumerate(self.current):
            box = [v*self.scale for v in region['box']]
            self.canvas.create_rectangle(*box, outline='#d93f31' if selected and selected[0]==i else '#2166e8', width=2)
            self.canvas.create_text(box[0],box[1],text=str(i+1),fill='#d93f31',anchor='sw')

    def arm(self, mode):
        if mode=='adjust' and not self.regions.curselection():
            self.status.set('请先选择一个区域。')
            return
        self.mode = mode
        self.status.set('按住鼠标拖出完整遮盖矩形；JPG导出会重新压缩整图。')

    def press(self, event):
        if self.mode:
            self.anchor = (self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
            self.drawing = self.canvas.create_rectangle(*self.anchor,*self.anchor,outline='red',width=2)

    def drag(self, event):
        if self.anchor:
            self.canvas.coords(self.drawing,*self.anchor,self.canvas.canvasx(event.x),self.canvas.canvasy(event.y))

    def release(self, event):
        if not self.anchor:
            return
        x0,y0 = self.anchor
        self.anchor = None
        x1,y1 = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        page = self.document['pages'][self.page_index]
        box = [max(0,int(min(x0,x1)/self.scale)),max(0,int(min(y0,y1)/self.scale)),min(page['size'][0],int(max(x0,x1)/self.scale)),min(page['size'][1],int(max(y0,y1)/self.scale))]
        if box[2]-box[0]<3 or box[3]-box[1]<3:
            raise ValueError('区域太小，请重新框选。')
        if self.mode=='adjust':
            page['overrides'][self.current[self.regions.curselection()[0]]['key']] = box
        else:
            original = simpledialog.askstring('补充遗漏', '请输入框内需要脱敏的原文（不含金额等其他内容）：',parent=self.window)
            if not original:
                self.mode = ''
                self.render()
                return
            kind = simpledialog.askstring('信息类型', '请输入：'+' / '.join(self.app.project.rules['enabled']),initialvalue='企业',parent=self.window)
            if kind not in self.app.project.rules['enabled']:
                raise ValueError('请选择已启用的信息类型。')
            existing = next((c for c in self.app.candidates if c.kind==kind and c.original==original),None)
            if any(c.original==original and c.kind!=kind for c in self.app.candidates):
                raise ValueError('相同原文已有其他类型，请回主窗口核对。')
            location = f'第{self.page_index+1}页/手工区域{len(page["lines"])+1}'
            page['lines'].append({'text':original,'box':box,'chars':[box]*len(original),'confidence':1.0,'location':location})
            if existing:
                existing.evidence.append((self.path,location,original))
                existing.approved = False
            else:
                ids=[int(t['id']) for c in self.app.candidates for t in TAG.finditer(c.replacement) if t['kind']==kind]
                ident=max([self.app.project.next_id(kind)-1]+ids)+1
                candidate=Candidate(kind,original,self.app.project.render(original,kind,ident),False,'手工框选补充，需审核',evidence=[(self.path,location,original)])
                self.app.candidates.append(candidate)
                audit.review(self.app.project,[candidate],'add',self.app.batch_id)
            # Exact user rectangle takes priority over OCR padding.
            page['overrides'][f'{location}:0:{len(original)}:{original}'] = box
            self.app.refresh()
        page['reviewed'] = ''
        visual.store(self.app.project,self.document)
        self.mode = ''
        self.render()

    def confirm(self):
        self.render()
        page=self.document['pages'][self.page_index]
        page['reviewed']=visual.signature(self.current)
        visual.store(self.app.project,self.document)
        operation=audit.Operation(self.app.project,'review',source=self.path,batch_id=self.app.batch_id)
        operation.item(f'第{self.page_index+1}页', '',page['reviewed'],action='visual_page_review')
        operation.finish('succeeded','人工确认页面遮盖预览；OCR仍可能漏检',{'source_hash':self.document['hash'],'regions':self.current})
        self.render()
