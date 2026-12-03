"""Ship host-agent instructions separately from runtime and domain implementations."""
from pathlib import Path
from zipfile import ZipFile

BUILTIN_SKILLS = (
    'skills/routinekeel-internal', 'skills/mermaid-diagram', 'skills/documa-evidence', 'skills/documa-skill-loader',
)


def write_embedded_skills(destination, wheel):
    """Expose the bundled skills to hosts that can only read application files."""
    with ZipFile(wheel) as archive:
        for skill in BUILTIN_SKILLS:
            prefix = f'flow_base/_{skill}/'
            names = [name for name in archive.namelist() if name.startswith(prefix)]
            if prefix + 'SKILL.md' not in names:
                raise ValueError(f'Missing built-in RoutineKeel skill in runtime wheel: {skill}')
            for name in names:
                relative = name.removeprefix(prefix)
                if any(part in {'', '.', '..'} for part in relative.split('/')) or '\\' in relative or ':' in relative:
                    raise ValueError(f'Invalid bundled skill path: {relative}')
                target = Path(destination) / skill / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))

WORKSPACE_GUIDE = '''# flow_base 工作區的 Agent 入口

- 每次開啟或恢復專案對話，依 [flow_base/AGENTS.md](flow_base/AGENTS.md) 載入內建技能及讀取文件。例行執行另讀目標流程指引，由同一底座服務獨立的流程專案。
- 工作流交付先取得當版流程確認再試工具，送交另取同版答覆，續作保留原工作。
- 依本次狀態、報告及實際收據判定結果。由宿主與底座接續可自行完成的工作，實質取捨與授權交由使用者。
'''


def write_workspace_guide(workspace):
    (Path(workspace) / 'AGENTS.md').write_text(WORKSPACE_GUIDE, encoding='utf-8')


def write_package_guide(destination, project):
    destination, project = Path(destination), Path(project)
    if project.name == 'flow_base':
        content = Path(__file__).with_name('agent_guidance.md').read_text(encoding='utf-8')
    elif (project / 'AGENTS.md').is_file():
        content = (project / 'AGENTS.md').read_text(encoding='utf-8')
    else:
        content = '''# 流程包 Agent 入口

先讀 ../../flow_base/AGENTS.md 的通用執行契約，以及本目錄 flow.json、README.md 與 settings.json（若存在）。用根層底座 catalog → plan → run 執行本流程，不重新發明實作。工作區為上兩層的 RoutineKeel 根目錄；流程能力、參數及驗收由本包宣告，不把規則寫入底座。
'''
    (destination / 'AGENTS.md').write_text(content, encoding='utf-8')
