# -*- mode: python ; coding: utf-8 -*-
import sys

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

sys.setrecursionlimit(sys.getrecursionlimit() * 5)

block_cipher = None

datas = collect_data_files('langchain')
datas += collect_data_files('langchain_core')
datas += collect_data_files('langchain_openai')
datas += collect_data_files('langchain_text_splitters')
datas += [('src/qualcoder/ai_prompts', 'qualcoder/ai_prompts')]
datas += collect_data_files('transformers', include_py_files=True)
datas += collect_data_files('plotly')
datas += collect_data_files('pymupdf')
datas += collect_data_files('jieba3')
# datas += collect_data_files('sentence_transformers')
datas += copy_metadata('tqdm')
datas += copy_metadata('regex')
datas += copy_metadata('requests')
datas += copy_metadata('packaging')
datas += copy_metadata('filelock')
datas += copy_metadata('numpy')
datas += copy_metadata('huggingface-hub')
# datas += copy_metadata('safetensors')
datas += copy_metadata('pyyaml')
datas += copy_metadata('torch')
datas += copy_metadata('tokenizers')
datas += [('src/qualcoder/i18n', 'qualcoder/i18n')]
datas += [('LICENSE.txt', '.')]

hiddenimports = collect_submodules('transformers')
hiddenimports += collect_submodules('pydantic')
hiddenimports += collect_submodules('mcp.server')
hiddenimports += collect_submodules('mcp.client')
hiddenimports += collect_submodules('mcp.types')
hiddenimports += collect_submodules('uvicorn')
hiddenimports += ['scipy._external.array_api_compat.numpy.fft']

a = Analysis(
    ['src/qualcoder/__main__.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PyQt5"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
binary_exclusions = (
    'torch/test/',
    'torch/bin/test_',
    'torch/bin/FileStoreTest',
    'torch/bin/HashStoreTest',
    'torch/bin/TCPStoreTest',
    'torch/bin/protoc-',
    'torch/lib/libjitbackend_test',
    'torch/lib/libtorchbind_test',
)

data_exclusions = (
    'torch/include/',
    'torch/share/',
    'torch/test/',
    'torch/utils/hipify/',
    'jieba3/data/model.large.pickle',
    'jieba3/data/model.small.pickle',
    'plotly/labextension/',
    'plotly/package_data/datasets/',
    'plotly/package_data/widgetbundle.js',
)


def filter_toc(entries, exclusions):
    return [
        entry for entry in entries
        if not any(entry[0].startswith(prefix) for prefix in exclusions)
    ]


a.binaries = filter_toc(a.binaries, binary_exclusions)
a.datas = filter_toc(a.datas, data_exclusions)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

#splash = Splash('qualcoder.png',
#                binaries=a.binaries,
#                datas=a.datas,
#                text_pos=(10, 50),
#                text_size=12,
#                text_color='black')

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name='QualCoder',
    debug=False,
    bootloader_ignore_signals=False,
    strip=sys.platform == 'linux', # Only strips debug strings for linux -> smaller binary
    upx=True,
    console=sys.platform == 'win32',
    hide_console='hide-early' if sys.platform == 'win32' else None,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='qualcoder.png',
)


# no COLLECT in one file mode!
# Instead, binaries, zipfiles, datas, etc. are integrated into the exe

# no MacOS bundle possible in one file mode. MacOS bundles are always folders. 
