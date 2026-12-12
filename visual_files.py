"""Local raster documents. Original pixels outside reviewed rectangles are retained."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import threading

from core import Project, digest

EXTENSIONS = ('.pdf', '.png', '.jpg', '.jpeg')
SCALE = 2.5  # 180 dpi; saved PDF pages keep their point dimensions.
_lock = threading.Lock()  # PDFium and the shared OCR session are not thread safe.
_ocr = None


def initialize(project):
    project.db.execute('CREATE TABLE IF NOT EXISTS visual_documents (hash TEXT PRIMARY KEY, payload TEXT NOT NULL)')


def store(project, document):
    initialize(project)
    with project.db:
        project.db.execute('INSERT OR REPLACE INTO visual_documents VALUES (?,?)',
                           (document['hash'], json.dumps(document, ensure_ascii=False)))


def cached(project, path):
    initialize(project)
    row = project.db.execute('SELECT payload FROM visual_documents WHERE hash=?', (digest(path),)).fetchone()
    return json.loads(row[0]) if row else None


def page_image(path, index):
    from PIL import Image, ImageOps
    if Path(path).suffix.lower() == '.pdf':
        import pypdfium2 as pdfium
        with _lock, pdfium.PdfDocument(str(path)) as pdf:
            page = pdf[index]
            try:
                if page.get_width()*page.get_height()*SCALE*SCALE > 40_000_000:
                    raise ValueError('页面超过4000万像素，请缩小后处理。')
                bitmap = page.render(scale=SCALE)
                try:
                    return bitmap.to_pil().convert('RGB')
                finally:
                    bitmap.close()
            finally:
                page.close()
    with Image.open(path) as image:
        if image.width*image.height > 40_000_000:
            raise ValueError('图片超过4000万像素，请缩小后处理。')
        if getattr(image, 'n_frames', 1) != 1:
            raise ValueError('暂不支持多帧图片，请先拆分为单张 PNG。')
        image = ImageOps.exif_transpose(image).convert('RGBA')
        background = Image.new('RGBA', image.size, 'white')
        background.alpha_composite(image)
        return background.convert('RGB')


def bounds(points):
    return [math.floor(min(p[0] for p in points)), math.floor(min(p[1] for p in points)),
            math.ceil(max(p[0] for p in points)), math.ceil(max(p[1] for p in points))]


def recognize(image):
    global _ocr
    import numpy as np
    import rapidocr
    from rapidocr import RapidOCR
    with _lock:
        if _ocr is None:
            models = Path(rapidocr.__file__).parent / 'models'
            names = {'Det':'PP-OCRv6_det_small.onnx', 'Rec':'PP-OCRv6_rec_small.onnx', 'Cls':'ch_ppocr_mobile_v2.0_cls_mobile.onnx'}
            if any(not (models/name).is_file() for name in names.values()):
                raise ValueError('缺少本地OCR模型，请重新解压完整软件包。')
            params = {f'{kind}.model_path':str(models/name) for kind,name in names.items()}
            params.update({'EngineConfig.onnxruntime.intra_op_num_threads':2,
                           'EngineConfig.onnxruntime.inter_op_num_threads':2,
                           'Global.font_path':str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/msyh.ttc'),
                           'Global.log_level':'error'})
            _ocr = RapidOCR(params=params)
        result = _ocr(np.asarray(image)[:, :, ::-1].copy(), return_word_box=True, return_single_char_box=True, text_score=0.25)
    lines = []
    for index,(box,text,confidence) in enumerate(zip(result.boxes if result.boxes is not None else [], result.txts or [], result.scores or [])):
        chars = []
        # RapidOCR supplies Chinese character and Latin word boxes; each word is
        # erased in full if its individual character positions are unavailable.
        words = result.word_results[index] if index<len(result.word_results) else ()
        if words and ''.join(w[0] for w in words) == text:
            for word, _, word_box in words:
                if word_box is None:
                    chars = []
                    break
                chars.extend([bounds(word_box)] * len(word))
        if len(chars) != len(text):
            chars = [bounds(box)] * len(text)
        lines.append({'text': text, 'box': bounds(box), 'chars': chars, 'confidence': float(confidence)})
    return lines


def read_document(project, path):
    document = cached(project, path)
    if document:
        return document
    file_hash = digest(path)
    count, sizes = 1, []
    if Path(path).suffix.lower() == '.pdf':
        import pypdfium2 as pdfium
        with _lock, pdfium.PdfDocument(str(path)) as pdf:
            count = len(pdf)
            if not 1 <= count <= 200:
                raise ValueError('PDF 必须有1至200页，请检查或拆分后处理。')
            for i in range(count):
                page = pdf[i]
                try:
                    sizes.append(list(page.get_size()))
                finally:
                    page.close()
    document = {'hash': file_hash, 'pages': [], 'engine': 'RapidOCR 3.10.0 / PP-OCRv6', 'scale': SCALE}
    for i in range(count):
        image = page_image(path, i)
        if image.width * image.height > 40_000_000:
            raise ValueError('页面超过4000万像素，请缩小或拆分后处理。')
        page = {'size': list(image.size), 'points': sizes[i] if sizes else list(image.size),
                'lines': recognize(image), 'overrides': {}, 'reviewed': ''}
        for number, line in enumerate(page['lines'], 1):
            line['location'] = f'第{i + 1}页/文字区域{number}'
        document['pages'].append(page)
        image.close()
    if digest(path) != file_hash:
        raise ValueError('识别期间文件发生变化，请重新导入。')
    store(project, document)
    return document


def records(project, path):
    for page in read_document(project, path)['pages']:
        for line in page['lines']:
            yield str(path), line['location'], line['text'], ''


def plan(project, path, document, validate=True):
    pages = []
    for page in document['pages']:
        regions = []
        for line in page['lines']:
            changes = []
            project.substitute(line['text'], number_kind=project.field_kind(path, line['location'], line['text']), record_change=changes.append)
            for change in changes:
                start, end = change['start'], change['end']
                boxes = line['chars'][start:end]
                if not boxes:
                    raise ValueError('文字位置无法定位，请重新识别。')
                key = f'{line["location"]}:{start}:{end}:{change["before"]}'
                box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
                # Leave a small margin for anti-aliased glyph edges.
                box = [max(0, box[0]-2), max(0, box[1]-2), min(page['size'][0], box[2]+2), min(page['size'][1], box[3]+2)]
                box = page['overrides'].get(key, box)
                if not (0 <= box[0] < box[2] <= page['size'][0] and 0 <= box[1] < box[3] <= page['size'][1]):
                    raise ValueError('遮盖区域超出页面或面积为零，请调整。')
                regions.append({**change, 'key': key, 'box': box, 'location': line['location']})
        # Overlapping masks can destroy another replacement label. Require explicit
        # geometry correction rather than silently exporting unreadable tokens.
        for i, a in enumerate(regions) if validate else []:
            for b in regions[i+1:]:
                x0, y0, x1, y1 = a['box']
                u0, v0, u1, v1 = b['box']
                if max(x0,u0) < min(x1,u1) and max(y0,v0) < min(y1,v1):
                    raise ValueError('遮盖区域重叠，请在页面复核中调整或排除重复识别项。')
        pages.append(regions)
    return pages


def preview_plan(project, path, document, candidates):
    from dataclasses import replace
    with tempfile.TemporaryDirectory(prefix='yindun-review-') as folder:
        shadow = Project(Path(folder) / 'review.db')
        try:
            project.db.backup(shadow.db)
            shadow.db.close()
            shadow = Project(Path(folder) / 'review.db')
            shadow.save_review([replace(c, approved=True) for c in candidates], 'preview')
            return plan(shadow, path, document, validate=False)
        finally:
            shadow.db.close()


def signature(regions):
    return hashlib.sha256(json.dumps(regions, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def paint(image, regions):
    from PIL import ImageDraw, ImageFont
    result = image.copy()
    draw = ImageDraw.Draw(result)
    font_path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc'
    for region in regions:
        x0, y0, x1, y1 = region['box']
        text = region['after']
        width, height = x1-x0, y1-y0
        # Never truncate the project token. Small original boxes produce small
        # labels, visible in zoom; the full value remains in the operation log.
        font = ImageFont.truetype(str(font_path), max(1, height-2))
        while font.size > 1 and draw.textbbox((0,0), text, font=font)[2] > width-2:
            font = ImageFont.truetype(str(font_path), font.size-1)
        draw.rectangle((x0,y0,x1-1,y1-1), fill='white')
        # Clip the label strictly to the reviewed rectangle.
        from PIL import Image
        label = Image.new('RGB', (width,height), 'white')
        box = font.getbbox(text)
        ImageDraw.Draw(label).text((1,-box[1]), text, font=font, fill='black')
        result.paste(label, (x0,y0))
    return result


def export(project, source, target, reverse, details, reference, operation):
    import pypdfium2 as pdfium
    source, target = Path(source), Path(target)
    source_hash = digest(source)
    if reverse:
        import shutil
        from restoration import reference_info
        info = reference_info(project, source, reference)
        if not info['exact_copy_allowed']:
            raise ValueError('图片/PDF 仅支持按已记录输出哈希关联并核验原件后还原。文件被 AI 改写或缺少匹配原件时，暂不能可靠还原；请提供原件或从脱敏原始副本重试。')
        created = False
        try:
            with target.open('xb') as stream:
                created = True
                with Path(info['path']).open('rb') as original:
                    shutil.copyfileobj(original, stream)
            if digest(target) != info['hash'] or digest(source) != source_hash:
                raise ValueError('原件或输入在还原期间发生变化，已取消输出。')
        except Exception:
            if created:
                target.unlink(missing_ok=True)
            raise
        operation.item('完整文件（哈希核验）', source_hash, info['hash'], action='restore_from_original')
        details.update({'restore_mode': 'original_copy', 'replacements': 1, 'comparison': {'status': 'exact', 'label': '还原副本与已验证原件逐字节一致'}, 'validation': {'status': 'passed', 'scope': '输入关联历史、原件及输出 SHA256'}})
        return 1
    document = cached(project, source)
    if not document:
        raise ValueError('请先识别并逐页复核图片/PDF。')
    pages = plan(project, source, document)
    for index, (page, regions) in enumerate(zip(document['pages'], pages), 1):
        if page['reviewed'] != signature(regions):
            raise ValueError(f'第{index}页尚未复核或遮盖内容已变化，请打开“图片/PDF 逐页复核”。')
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    os.close(descriptor)
    count = 0
    created = False
    pdf = pdfium.PdfDocument.new() if source.suffix.lower() == '.pdf' else None
    try:
        for index, (page, regions) in enumerate(zip(document['pages'], pages)):
            original = page_image(source, index)
            redacted = paint(original, regions)
            if pdf is not None:
                with _lock:
                    output_page = pdf.new_page(*page['points'])
                    bitmap = pdfium.PdfBitmap.from_pil(redacted)
                    obj = pdfium.PdfImage.new(pdf)
                    obj.set_bitmap(bitmap)
                    obj.set_matrix(pdfium.PdfMatrix(page['points'][0], 0, 0, page['points'][1], 0, 0))
                    output_page.insert_obj(obj)
                    output_page.gen_content()
                    bitmap.close()
                    output_page.close()
            else:
                # Strip metadata by writing a fresh RGB image; JPEG stays JPEG.
                redacted.save(temporary, format='PNG' if target.suffix.lower()=='.png' else 'JPEG', **({} if target.suffix.lower()=='.png' else {'quality': 100, 'subsampling': 0}))
            for region in regions:
                operation.item(region['location'] + '/矩形' + str(region['box']), region['before'], region['after'], region['kind'], context=region['context'], start=region['start'], end=region['end'])
            count += len(regions)
            original.close()
            redacted.close()
        if pdf is not None:
            with _lock:
                pdf.save(temporary)
                pdf.close()
                pdf = None
                with pdfium.PdfDocument(temporary) as check:
                    if len(check) != len(pages):
                        raise ValueError('输出页数核验失败。')
                    for page in check:
                        if any(obj.type != pdfium.raw.FPDF_PAGEOBJ_IMAGE for obj in page.get_objects()):
                            raise ValueError('输出存在非图像对象，已取消。')
                        textpage = page.get_textpage()
                        try:
                            if textpage.get_text_range():
                                raise ValueError('输出仍包含文字层，已取消。')
                        finally:
                            textpage.close()
                            page.close()
        else:
            from PIL import Image, ImageChops
            with Image.open(temporary) as check:
                if check.size != tuple(document['pages'][0]['size']):
                    raise ValueError('输出图片尺寸核验失败。')
                if target.suffix.lower()=='.png':
                    original=page_image(source,0)
                    expected=paint(original,pages[0])
                    try:
                        if ImageChops.difference(expected,check.convert('RGB')).getbbox():
                            raise ValueError('输出图片像素核验失败。')
                    finally:
                        original.close()
                        expected.close()
        if digest(source) != source_hash:
            raise ValueError('处理期间源文件发生变化，已取消输出。')
        from validation import privacy_check
        details['privacy'] = privacy_check(project, temporary, target, len(pages))
        Path(temporary).rename(target)
        created = True
        details.update({'replacements': count, 'validation': {'status': 'passed', 'scope': '人工逐页复核签名、区域重绘、源文件哈希；PDF页数及无文字层', 'recognition_completeness': 'OCR可能漏检，未保证全部敏感信息已识别'}, 'visual_format': 'raster', 'pages': len(pages)})
        with project.db:
            project.db.execute('INSERT OR REPLACE INTO files VALUES (?,?,?,?)', (digest(target), str(source), source_hash, 'mask'))
        return count
    except Exception:
        if created:
            target.unlink(missing_ok=True)
        raise
    finally:
        if pdf is not None:
            pdf.close()
        Path(temporary).unlink(missing_ok=True)
