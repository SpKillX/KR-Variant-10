"""Собрать приложение с точным листингом текущих исходных файлов."""

from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    'crdtboard/__init__.py', 'crdtboard/crdt.py', 'crdtboard/store.py',
    'crdtboard/server.py', 'run_cluster.py', 'crdtboard/web/index.html',
    'crdtboard/web/style.css', 'crdtboard/web/app.js', 'crdtboard/web/documents.js',
    'tests/__init__.py', 'tests/test_crdt.py', 'tests/test_documents.py', 'tests/test_cluster.py',
    'Dockerfile', 'compose.yaml', '.dockerignore',
]


def main():
    revision = subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, text=True).strip()
    if subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', *FILES], cwd=ROOT).returncode:
        revision += ' с изменениями рабочего дерева'
    parts = ['# ПРИЛОЖЕНИЕ А ЛИСТИНГ ПРОГРАММЫ',
             f'Состояние исходного кода: {revision}.',
             'Листинг содержит полные тексты исполняемых модулей, интерфейса и тестов. '
             'Базы данных и служебные файлы не включены. Короткие и пустые файлы пакетов приведены для полноты состава.']
    languages = {'.py':'python', '.js':'javascript', '.css':'css', '.html':'html'}
    for index, name in enumerate(FILES, 1):
        path = ROOT / name
        source = path.read_text(encoding='utf-8')
        parts.append(f'## А.{index} {name}')
        language = languages.get(path.suffix, 'dockerfile' if path.name == 'Dockerfile' else 'yaml' if path.suffix == '.yaml' else 'text')
        parts.append(f'```{language}\n{source.rstrip()}\n```')
    target = ROOT / 'output/coursework/Приложение_А_Листинг.md'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('\n\n'.join(parts) + '\n', encoding='utf-8')
    print(f'Files: {len(FILES)}, output: {target}')


if __name__ == '__main__':
    main()
