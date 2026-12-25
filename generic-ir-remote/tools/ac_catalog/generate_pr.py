#!/usr/bin/env python3
"""Capture experimental AC encoders from open IRremoteESP8266 pull requests.

Each pull request in pr_sources.json is merged *alone* onto the pinned base
revision in a temporary git worktree, built with the same capture adapter as
generate.py, and only the listed protocol/model pairs are captured. Results are
merged into manifest.json with a `source` record (PR number, author, head SHA),
and the selector labels those choices `[exp. @author]`.

Usage (from generic-ir-remote/):
  python tools/ac_catalog/generate_pr.py --repo /path/to/IRremoteESP8266.git-clone --work /scratch
The clone must contain the base commit; PR heads are fetched from `origin`.
"""
import argparse, json, subprocess
from pathlib import Path
import generate as g

SOURCES = Path(__file__).with_name('pr_sources.json')

def git(repo, *args, check=True):
    return subprocess.run(['git', '-C', str(repo), *args], check=check, capture_output=True, text=True)

def prepare_tree(repo, base, source, tree):
    """Create a worktree with the PR head merged onto the pinned base."""
    if tree.exists():
        git(repo, 'worktree', 'remove', '--force', str(tree), check=False)
    git(repo, 'worktree', 'prune')  # forget worktrees whose folders were deleted
    if git(repo, 'cat-file', '-e', source['head'] + '^{commit}', check=False).returncode:
        git(repo, 'fetch', 'origin', 'pull/%d/head' % source['pr'])
    git(repo, '-c', 'core.autocrlf=false', 'worktree', 'add', '--detach', str(tree), base)
    merged = git(tree, '-c', 'user.name=catalog', '-c', 'user.email=catalog@invalid',
                 'merge', '--no-edit', '--no-ff', source['head'], check=False)
    if merged.returncode:
        raise RuntimeError('PR #%d no longer merges cleanly onto %s:\n%s' % (source['pr'], base, merged.stdout + merged.stderr))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', type=Path, required=True, help='git clone of IRremoteESP8266')
    ap.add_argument('--work', type=Path, required=True)
    ap.add_argument('--compiler', default='g++')
    ap.add_argument('--output', type=Path, default=Path('src/ac/catalog_data'))
    ap.add_argument('--only', type=int, nargs='*', help='PR numbers to (re)capture')
    ap.add_argument('--update-hashes', action='store_true',
                    help='record merged-tree hashes in pr_sources.json instead of checking them')
    args = ap.parse_args()
    config = json.loads(SOURCES.read_text(encoding='utf-8'))
    if config['base'] != g.REVISION:
        raise RuntimeError('pr_sources.json base differs from generate.py REVISION')
    manifest_path = Path('tools/ac_catalog/manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))['protocols']
    # Drop models whose PR was removed from pr_sources.json (merged or rejected upstream).
    listed = {s['pr'] for s in config['sources']}
    for entry in manifest:
        for model in [m for m in entry['models'] if 'pr' in (m.get('source') or {}) and m['source']['pr'] not in listed]:
            print('Removing', entry['protocol'], model['value'], 'from dropped PR #%d' % model['source']['pr'])
            (args.output / (model['module'] + '.lua')).unlink(missing_ok=True)
            entry['models'].remove(model)
    manifest = [e for e in manifest if e['models']]
    for source in config['sources']:
        if args.only and source['pr'] not in args.only:
            continue
        work = args.work / ('pr%d' % source['pr'])
        tree = work / 'tree'
        work.mkdir(parents=True, exist_ok=True)
        prepare_tree(args.repo.resolve(), config['base'], source, tree.resolve())
        digest = g.source_digest(tree)
        if args.update_hashes:
            source['tree_sha256'] = digest
        elif source.get('tree_sha256') != digest:
            raise RuntimeError('PR #%d merged tree hash differs from pr_sources.json; review the PR update, then rerun with --update-hashes' % source['pr'])
        exe, protocols, models = g.build(tree, work, args.compiler)
        provenance = ('IRremoteESP8266 PR #%d by @%s (head %s) merged onto %s; EXPERIMENTAL'
                      % (source['pr'], source['author'], source['head'][:10], config['base'][:10]))
        captured = g.generate(exe, protocols, models, work, args.output, set(source['capture']),
                              models_only=source['capture'], provenance=provenance)
        missing = [(p, v) for p, values in source['capture'].items() for v in values
                   if not any(e['protocol'] == p and any(m['value'] == v for m in e['models']) for e in captured)]
        if missing:
            raise RuntimeError('PR #%d captured nothing for %s' % (source['pr'], missing))
        record = {k: source[k] for k in ('pr', 'author', 'head', 'title')}
        for entry in captured:
            target = next((e for e in manifest if e['protocol'] == entry['protocol']), None)
            if target is None:
                target = {'protocol': entry['protocol'], 'models': []}
                manifest.append(target)
            for model in entry['models']:
                if model['value'] not in source['capture'][entry['protocol']]:
                    continue
                existing = next((m for m in target['models'] if m['value'] == model['value']), None)
                if existing and not existing.get('source'):
                    raise RuntimeError('PR #%d would replace pinned %s model %d' % (source['pr'], entry['protocol'], model['value']))
                target['models'] = [m for m in target['models'] if m['value'] != model['value']]
                target['models'].append(dict(model, source=record, capture=work.name))
        git(args.repo.resolve(), 'worktree', 'remove', '--force', str(tree.resolve()), check=False)
    if args.update_hashes:
        SOURCES.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8', newline='\n')
    for entry in manifest:
        entry['models'].sort(key=lambda m: m['value'])
    manifest.sort(key=lambda e: e['protocol'])
    # Write the merged manifest first; finalize() re-reads it to keep experimental rows.
    manifest_path.write_text(json.dumps({'revision': g.REVISION, 'source_sha256': g.SOURCE_SHA256,
                                         'protocols': manifest}, indent=2) + '\n', encoding='utf-8', newline='\n')
    g.finalize(manifest, args.output)

if __name__ == '__main__':
    main()
