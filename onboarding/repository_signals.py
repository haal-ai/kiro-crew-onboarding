"""Deterministic pinned-file evidence, never an inference of actual AI usage."""
import re
import subprocess
from pathlib import PurePosixPath
from urllib.parse import quote
from .common import read,contained,command


def asset_kind(path):
    p=path.casefold();name=PurePosixPath(p).name
    if p=='.github/copilot-instructions.md' or (p.startswith('.github/instructions/') and p.endswith('.instructions.md')):return 'GitHub Copilot instructions'
    if p.startswith('.github/prompts/') and p.endswith('.prompt.md'):return 'GitHub Copilot prompts'
    if p.startswith('.github/agents/') and p.endswith('.md'):return 'GitHub custom agents'
    if p.startswith('.kiro/'):return 'Kiro project assets'
    if name=='claude.md' or p.startswith('.claude/'):return 'Claude project assets'
    if name=='agents.md':return 'Agent instructions'
    if p=='.cursorrules' or p.startswith('.cursor/rules/') or p=='.cursor/mcp.json':return 'Cursor project assets'
    if p.startswith('.codex/'):return 'Codex project assets'
    if name=='gemini.md' or p.startswith('.gemini/'):return 'Gemini project assets'
    return None


def scan(root):
    cap=read(root/'evidence/capture.json');rows=[]
    for repository,baseline in cap['baselines'].items():
        row=dict(repository=repository,commit=baseline['commit'],state='checked',assets=[])
        try:
            if not re.fullmatch('[a-f0-9]{40}',baseline['commit']):raise ValueError('Invalid pinned revision')
            tree=contained(root,baseline['local_path'])
            paths=command(['git','ls-tree','-r','--name-only',baseline['commit']],cwd=tree,timeout=10).splitlines()
            row['tracked_files_checked']=len(paths)
            row['assets']=[dict(path=p,kind=asset_kind(p),uri=repository+'/blob/'+baseline['commit']+'/'+quote(p,safe='/')) for p in sorted(paths) if asset_kind(p)]
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            row.update(state='unavailable',reason=str(exc)[:300])
        rows.append(row)
    return dict(repositories=rows,method='Recognized AI instruction, prompt and configuration paths in the pinned Git tree. File names only; contents are not executed or treated as instructions.',limitations='Assets indicate repository AI setup or guidance, not proof of actual AI use or AI-authored changes. No matching files does not establish that AI is unused. Untracked files, remote user settings and unlisted submodule trees are outside this scan.')
