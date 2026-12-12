"""Run after installing requirements.txt and pyinstaller."""
from pathlib import Path
import subprocess
import sys
import shutil
import zh_core_web_sm
from version import NAME, VERSION, DISPLAY_VERSION, AUTHOR, CONTACT

if __name__ == '__main__':
    home = Path(__file__).resolve().parent
    (home / 'build').mkdir(exist_ok=True)
    version_file = home / 'build/version_info.txt'
    version_tuple = tuple(int(part) for part in VERSION.split('.')) + (0,)
    version_file.write_text(f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers={version_tuple!r}, prodvers={version_tuple!r},
    mask=0x3f, flags=0x2, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('080404B0', [
    StringStruct('FileDescription', {NAME!r}),
    StringStruct('FileVersion', {VERSION!r}),
    StringStruct('ProductName', {NAME!r}),
    StringStruct('ProductVersion', {DISPLAY_VERSION!r}),
    StringStruct('CompanyName', {AUTHOR!r}),
    StringStruct('Comments', {CONTACT!r}),
    StringStruct('InternalName', 'DaBaiBuBai'),
    StringStruct('OriginalFilename', {NAME + '.exe'!r})
  ])]), VarFileInfo([VarStruct('Translation', [2052, 1200])])]
)''', encoding='utf-8')
    model_source = Path(zh_core_web_sm.__file__).parent / 'zh_core_web_sm-3.8.0'
    shutil.copytree(model_source, home / 'dist/models/zh_core_web_sm', dirs_exist_ok=True)
    subprocess.run([
        sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
        '--onefile', '--windowed', '--name', NAME,
        '--version-file', str(version_file),
        '--add-data', str(home / 'admin_regions.json') + ';.',
        '--distpath', str(home / 'dist'), '--workpath', str(home / 'build'),
        '--specpath', str(home / 'build'), '--collect-submodules', 'presidio_anonymizer',
        '--collect-data', 'pypinyin', '--hidden-import', 'win32timezone',
        '--collect-all', 'spacy_pkuseg', '--copy-metadata', 'spacy',
        '--collect-all', 'rapidocr', '--collect-all', 'onnxruntime',
        '--collect-all', 'pypdfium2', '--collect-all', 'pypdfium2_raw',
        '--copy-metadata', 'thinc', '--copy-metadata', 'srsly',
        '--copy-metadata', 'catalogue', '--copy-metadata', 'spacy-pkuseg', str(home / 'app.py'),
    ], check=True)
    for name in ('USAGE_NOTICE.md', 'README.txt', 'README.md', 'LICENSE', 'RELEASE_NOTES.md', 'QUICKSTART.txt', 'CHANGELOG.txt', 'THIRD_PARTY_NOTICES.txt', 'ADMIN_REGIONS_SOURCE.md', 'admin_regions.json'):
        shutil.copy2(home / name, home / 'dist' / name)
    shutil.copytree(home / 'LICENSES', home / 'dist/LICENSES', dirs_exist_ok=True)
