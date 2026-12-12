"""Offline spaCy inference. Never downloads a model while processing documents."""
from functools import lru_cache
from pathlib import Path
import re
import sys

MODEL_NAME = 'zh_core_web_sm'
MODEL_VERSION = '3.8.0'
LABEL_KINDS = {'ORG': '企业', 'PERSON': '姓名', 'GPE': '地址', 'LOC': '地址', 'FAC': '地址'}


@lru_cache(maxsize=1)
def model():
    try:
        import spacy
        if getattr(sys, 'frozen', False):
            path = Path(sys.executable).parent / 'models' / MODEL_NAME
        else:
            import zh_core_web_sm
            path = Path(zh_core_web_sm.__file__).parent / f'{MODEL_NAME}-{MODEL_VERSION}'
        if not (path / 'config.cfg').is_file():
            raise FileNotFoundError('缺少随软件提供的 models 文件夹。')
        nlp = spacy.load(path, disable=['tagger', 'parser', 'attribute_ruler', 'senter'])
        if nlp.meta['version'] != MODEL_VERSION:
            raise ValueError('中文模型版本与软件不一致。')
        return nlp
    except Exception as error:
        raise ValueError('本地中文模型加载失败，本次识别未完成。请完整解压软件包；也可在规则设置中关闭中文模型，仅使用规则。详情：' + str(error)) from error


def entities(texts):
    """Return text -> [(start, end, label)]; overlapping slices avoid truncating long inputs."""
    texts = list(dict.fromkeys(text for text in texts if re.search(r'[\u4e00-\u9fff]{2}', text)))
    if not texts:
        return {}
    origins, chunks = [], []
    for text in texts:
        for start in range(0, len(text), 1900):
            origins.append((text, start))
            chunks.append(text[start:start + 2000])
    found = {text: set() for text in texts}
    nlp = model()
    for (text, offset), doc in zip(origins, nlp.pipe(chunks, batch_size=32)):
        for entity in doc.ents:
            if entity.label_ in LABEL_KINDS:
                found[text].add((offset + entity.start_char, offset + entity.end_char, entity.label_))
    return {text: sorted(spans) for text, spans in found.items()}


def description(enabled):
    return {'enabled': bool(enabled), 'name': MODEL_NAME if enabled else None,
            'version': MODEL_VERSION if enabled else None,
            'policy': '模型新增发现需审核；地点片段不代表完整地址；不联网推理'}
