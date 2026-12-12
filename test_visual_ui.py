"""Exercise actual OCR scan integration and manual page review controls."""
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from tkinterdnd2 import TkinterDnD
from app import App
from visual_ui import VisualReview
from test_visual import fixture
import visual_files as visual
import rules


def test():
    root=TkinterDnD.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder)
            app=App(root)
            app.select(folder/'test.db')
            try:
                settings=rules.preset()
                settings['ner_enabled']=False
                app.project.set_rules(settings)
                app.background=lambda job,done:done(job())
                fixture(folder/'input.png').close()
                app.analyze([str(folder/'input.png')])
                assert app.candidates and all(not c.approved for c in app.candidates)
                app.select_rows(app.tree)
                app.accept()
                assert not any(not c.approved for c in app.candidates)
                with patch('app.filedialog.askdirectory') as choose:
                    try:
                        app.export()
                    except ValueError as error:
                        assert '未复核' in str(error)
                    else:
                        raise AssertionError('Page review must block export')
                    choose.assert_not_called()
                review=VisualReview(app,app.paths)
                root.update_idletasks()
                time.sleep(0.12)
                root.update()
                assert review.current and review.photo.width()>0
                assert review.photo.width()>=min(400,review.canvas.winfo_width()-25)
                review.preview.set(True)
                review.render()
                review.confirm()
                assert review.document['pages'][0]['reviewed']==visual.signature(review.current)
                review.regions.selection_set(0)
                review.arm('adjust')
                box=review.current[0]['box']
                x0,y0,x1,y1=box
                review.anchor=((x0+1)*review.scale,y0*review.scale)
                review.release(SimpleNamespace(x=x1*review.scale,y=y1*review.scale))
                assert not review.document['pages'][0]['reviewed']
                review.arm('add')
                review.anchor=(30*review.scale,500*review.scale)
                with patch('visual_ui.simpledialog.askstring',side_effect=['河北补充示例有限公司','企业']):
                    review.release(SimpleNamespace(x=600*review.scale,y=560*review.scale))
                added=next(c for c in app.candidates if c.original=='河北补充示例有限公司')
                assert not added.approved and added.evidence[0][1].startswith('第1页/手工区域')
                assert len(review.current)>=3
                review.window.geometry('800x560')
                root.update_idletasks()
                assert review.canvas.winfo_height()>150
                review.window.destroy()
            finally:
                app.project.db.close()
    finally:
        root.destroy()
    print('PASS: drag-format scan integration; OCR pending; page-gated export; raster preview; rectangle adjustment; manual omitted region; 800x560 layout')


if __name__=='__main__':
    test()
