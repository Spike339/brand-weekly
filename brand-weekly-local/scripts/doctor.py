"""Dependency and output checks. No application startup or external connections."""
from importlib import metadata
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def environment(output=None):
    info = {'python':sys.version.split()[0], 'dependencies':{}, 'errors':[]}
    if sys.version_info < (3,11):
        info['errors'].append('需要 Python 3.11 或更高版本。')
    for line in (ROOT/'requirements.txt').read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        package, version = line.split('==', 1)
        try:
            installed = metadata.version(package)
        except metadata.PackageNotFoundError:
            installed = None
        info['dependencies'][package] = installed
        if installed != version:
            info['errors'].append(f'请安装 {package}=={version}。')
    try:
        from title_filter import load_rules
        load_rules()
    except (OSError, ValueError, TypeError, AttributeError) as error:
        info['errors'].append(f'广告配置不可用。{error}')
    if output:
        path = Path(output).absolute()
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if path.exists() or path.is_symlink():
            info['errors'].append('目标已存在，请换一个文件名。')
        if not parent.is_dir() or not os.access(parent, os.W_OK):
            info['errors'].append('输出目录不可写。')
    info['ready'] = not info['errors']
    return info


if __name__ == '__main__':
    status = environment(sys.argv[1] if len(sys.argv)>1 else None)
    print(json.dumps(status, ensure_ascii=False))
    sys.exit(0 if status['ready'] else 2)
