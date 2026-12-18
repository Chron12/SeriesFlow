import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _dockerfile_copy_lines():
    with open(os.path.join(REPO_ROOT, 'Dockerfile')) as f:
        return [line.split() for line in f if line.strip().startswith('COPY ')]


def _imported_top_level_modules():
    names = set()
    for src in ('episeerr.py', 'media_processor.py'):
        with open(os.path.join(REPO_ROOT, src)) as f:
            for m in re.finditer(r'^\s*(?:import|from)\s+(\w+)', f.read(), re.M):
                names.add(m.group(1))
    return {n for n in names if os.path.isfile(os.path.join(REPO_ROOT, n + '.py'))}


def test_dockerfile_copies_every_imported_root_module():
    copies = _dockerfile_copy_lines()
    sources = {c[1] for c in copies if len(c) == 3}
    wildcard = '*.py' in sources
    assert _imported_top_level_modules()
    for mod in _imported_top_level_modules():
        assert wildcard or mod + '.py' in sources, f'Dockerfile does not COPY {mod}.py'
