"""Build deliberately broken, cross-platform snapshots for maintenance tests."""
from pathlib import Path


def maintenance_files(root):
    # Only the pinned checks, regression tests and their project dependencies.
    modules = (
        'developer_checks', 'test_project_graph', 'test_project_upgrade',
        'test_solution_memory', 'agent', 'engine', 'unified_local_ai', 'repo_index', 'project_graph',
        'jarvis_acceleration', 'jarvis_research_guard', 'jarvis_filesystem',
        'jarvis_fast_index', 'memory_rank', 'solution_memory', 'orchestrator',
        'project_runner', 'project_audit', 'project_dashboard', 'project_metrics',
        'project_repair',
    )
    return {name + '.py': (Path(root) / (name + '.py')).read_bytes() for name in modules}


def broken_readiness_files(root):
    files=maintenance_files(root)
    # The baseline must be broken even when the working source already has the fix.
    runner=files['project_runner.py'].decode('utf8').replace('\r\n','\n')
    runner=runner.replace("        if any(row['status']=='running' for row in rows.values()):return []\n",'',1)
    dashboard=files['project_dashboard.py'].decode('utf8').replace('\r\n','\n')
    dashboard=dashboard.replace("        elif status=='pending':status='ready' if name in ready else 'blocked'",
        "        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'")
    files['project_runner.py']=runner.encode('utf8')
    files['project_dashboard.py']=dashboard.encode('utf8')
    return files
