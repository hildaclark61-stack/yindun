"""Real local OCR, pixel preservation, raster PDF export and hash-bound restoration."""
from pathlib import Path
import tempfile
import json

from PIL import Image, ImageDraw, ImageFont, ImageChops
import pypdfium2 as pdfium
from core import Project, digest, scan
from files import records, export_file
import visual_files as visual


def fixture(path):
    image=Image.new('RGB',(1600,650),'white')
    draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',36)
    draw.text((60,70),'收到河北雄峰科技有限公司支付的货款 12345.67元',font=font,fill='black')
    draw.text((60,200),'证件号：11010519491231002X',font=font,fill='black')
    draw.text((60,330),'金额 12345.67    日期 2026-12-11',font=font,fill='black')
    image.save(path)
    return image


def expect_error(call, contains):
    try:
        call()
    except ValueError as error:
        assert contains in str(error),(contains,str(error))
    else:
        raise AssertionError('Expected rejection: '+contains)


def test():
    with tempfile.TemporaryDirectory() as folder:
        folder=Path(folder)
        project=Project(folder/'project.db')
        project.rules['ner_enabled']=False
        image=fixture(folder/'input.png')
        rows=list(records(folder/'input.png',project.rules,project))
        assert any('河北雄峰科技有限公司' in r[2] for r in rows),rows
        findings=scan(project,rows)
        assert any(c.original=='河北雄峰科技有限公司' for c in findings),[(c.kind,c.original) for c in findings]
        for c in findings:
            c.approved=True
        project.save_review(findings,'test')
        document=visual.cached(project,folder/'input.png')
        regions=visual.plan(project,folder/'input.png',document)
        assert regions[0]
        # Company can share an OCR line with business text: do not erase the line.
        company=next(r for r in regions[0] if r['before']=='河北雄峰科技有限公司')
        assert company['box'][2]<1100,company
        output=folder/'out.png'
        expect_error(lambda:export_file(project,folder/'input.png',output),'尚未复核')
        assert not output.exists()
        for page,plan in zip(document['pages'],regions):
            page['reviewed']=visual.signature(plan)
        visual.store(project,document)
        details={}
        export_file(project,folder/'input.png',output,details=details)
        assert details['history_status']=='succeeded'
        with Image.open(output) as result:
            assert result.size==image.size and not result.info
            expected=visual.paint(image,regions[0])
            assert ImageChops.difference(expected,result).getbbox() is None
            # Independent outside-region invariant: original pixels are untouched.
            delta=ImageChops.difference(image,result)
            for region in regions[0]:
                x0,y0,x1,y1=region['box']
                ImageDraw.Draw(delta).rectangle((x0,y0,x1-1,y1-1),fill='black')
            assert delta.getbbox() is None
            assert ImageChops.difference(image.crop((60,330,1500,400)),result.crop((60,330,1500,400))).getbbox() is None
        restored=folder/'restored.png'
        export_file(project,output,restored,reverse=True)
        assert digest(restored)==digest(folder/'input.png')
        altered=folder/'altered.png'
        with Image.open(output) as result:
            result.putpixel((0,0),(0,0,0))
            result.save(altered)
        expect_error(lambda:export_file(project,altered,folder/'blocked.png',reverse=True),'暂不能可靠还原')
        # A geometry or replacement change invalidates review, including zero-hit pages.
        document['pages'][0]['overrides'][company['key']]=[60,60,800,130]
        visual.store(project,document)
        expect_error(lambda:export_file(project,folder/'input.png',folder/'changed.png'),'尚未复核')
        # Two-page scanned PDF, mixed page dimensions, rebuild without text objects.
        source_pdf=folder/'input.pdf'
        image.save(source_pdf,'PDF',save_all=True,append_images=[Image.new('RGB',(700,900),'white')],resolution=180)
        pdf_rows=list(records(source_pdf,project.rules,project))
        assert any('河北雄峰' in r[2] for r in pdf_rows),pdf_rows
        doc=visual.cached(project,source_pdf)
        plans=visual.plan(project,source_pdf,doc)
        for page,plan in zip(doc['pages'],plans):
            page['reviewed']=visual.signature(plan)
        visual.store(project,doc)
        target=folder/'out.pdf'
        pdf_details = {}
        export_file(project,source_pdf,target,details=pdf_details)
        assert pdf_details['privacy']['ocr_pages'] == 2
        assert pdf_details['privacy']['counts']['OCR 无可识别文字'] >= 1
        with pdfium.PdfDocument(target) as pdf:
            assert len(pdf)==2
            for i in range(2):
                page=pdf[i]
                assert all(abs(a-b)<0.1 for a,b in zip(page.get_size(),doc['pages'][i]['points']))
                text=page.get_textpage()
                assert text.get_text_range()==''
                assert all(obj.type==pdfium.raw.FPDF_PAGEOBJ_IMAGE for obj in page.get_objects())
                text.close()
                page.close()
        restored_pdf=folder/'restored.pdf'
        export_file(project,target,restored_pdf,reverse=True)
        assert digest(restored_pdf)==digest(source_pdf)
        # Known output with unavailable/changed original cannot be called restored.
        source_pdf.write_bytes(b'changed original')
        expect_error(lambda:export_file(project,target,folder/'blocked.pdf',reverse=True),'暂不能可靠还原')
        counts=dict(project.db.execute("SELECT action,count(*) FROM operation_items GROUP BY action"))
        assert counts['replace']>=2 and counts['restore_from_original']==2
        project.db.close()
    print('PASS: real Chinese OCR/character boxes; page-review gate; PNG exact pixels outside masks; image-only multipage PDF; region logs; original hash restoration; modified inputs/originals blocked')


if __name__=='__main__':
    test()
