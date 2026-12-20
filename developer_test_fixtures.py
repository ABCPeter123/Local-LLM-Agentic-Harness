"""Build deliberately broken, cross-platform snapshots for maintenance tests."""
from pathlib import Path


def broken_readiness_files(root):
    files={p.name:p.read_bytes() for p in Path(root).glob('*.py')}
    # The baseline must be broken even when the working source already has the fix.
    runner=files['project_runner.py'].decode('utf8').replace('\r\n','\n')
    runner=runner.replace("        if any(row['status']=='running' for row in rows.values()):return []\n",'',1)
    dashboard=files['project_dashboard.py'].decode('utf8').replace('\r\n','\n')
    dashboard=dashboard.replace("        elif status=='pending':status='ready' if name in ready else 'blocked'",
        "        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'")
    files['project_runner.py']=runner.encode('utf8')
    files['project_dashboard.py']=dashboard.encode('utf8')
    return files
