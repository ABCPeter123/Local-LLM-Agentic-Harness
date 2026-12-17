"""Pinned maintenance acceptance checks. Executed against a candidate source directory."""
import argparse
import contextlib
import io
import math
import sys
import unittest
import json
import tempfile
from pathlib import Path


def memory_checks():
    from memory_rank import rank
    docs=['clamp value','database index','bound number','']
    expected=rank('bound input',docs)
    assert len(expected)==len(docs)
    assert expected[0]>0 and expected[1]==0
    assert all(math.isfinite(x) and -1e-12<=x<=1+1e-12 for x in expected)
    assert rank('bound input',iter(docs))==expected
    assert rank('',iter(docs))==[0.0]*len(docs)
    assert rank('',iter(()))==[]
    assert rank('bound input',iter(()))==[]
    assert rank('bound input',tuple(docs))==expected


def graph_checks():
    from project_graph import DependencyGraph, import_refs
    sources={'main.py':'from . import helper','helper.py':'x=1',
             'pkg/__init__.py':'','pkg/api.py':'from .. import helper\nfrom . import local',
             'pkg/local.py':'x=1','pkg/deep/__init__.py':'',
             'pkg/deep/api.py':'from .. import local\nfrom ... import helper'}
    g=DependencyGraph({p:import_refs(p,s) for p,s in sources.items()})
    expected={'main.py':set(),'pkg/api.py':{'pkg/local.py'},'pkg/deep/api.py':{'pkg/local.py'}}
    errors=[]
    def equal(label,actual,wanted):
        if actual!=wanted:errors.append(f'{label}: expected {wanted!r}, got {actual!r}')
    for path,wanted in expected.items():equal('Relative imports from '+path,g.outgoing[path],wanted)
    equal('Incoming local imports',g.incoming['pkg/local.py'],{'pkg/api.py','pkg/deep/api.py'})
    equal('Invalid relative imports to helper.py',g.incoming['helper.py'],set())
    absolute=DependencyGraph({'main.py':import_refs('main.py','import helper'),'helper.py':[]})
    equal('Absolute import at root',absolute.outgoing['main.py'],{'helper.py'})
    assert not errors,'; '.join(errors)



def readiness_checks(scheduler_only=False):
    from project_runner import Project
    from project_dashboard import render
    with tempfile.TemporaryDirectory() as directory:
        base=Path(directory);work=base/'work';work.mkdir()
        (base/'check.py').write_text('pass',encoding='utf8')
        manifest=base/'project.json'
        manifest.write_text(json.dumps({'tasks':[{'id':key,'objective':'Task '+key,'depends':deps,'verify_python':'check.py'} for key,deps in [('first',[]),('independent',[]),('dependent',['first'])]]}),encoding='utf8')
        project=Project(work,manifest,base);data=project.load()
        def dashboard():
            project.save(data);return render(project,project.state/'dashboard.html').read_text(encoding='utf8')
        errors=[]
        def equal(scenario,subject,actual,expected):
            if actual!=expected:errors.append(f'{scenario}: {subject}: expected {expected!r}, got {actual!r}')
        def status(page,scenario,key,value):
            marker='<strong>'+key+'</strong>'
            if marker not in page:
                errors.append(f'{scenario}: dashboard row {key} is missing');return
            row=page.split(marker,1)[1].split('</tr>',1)[0]
            cells=row.split('<td>')
            actual=cells[2].split('</td>',1)[0] if len(cells)>2 else '<missing status>'
            equal(scenario,'dashboard '+key,actual,value)
        def scenario(label,ready,expected):
            equal(label,'Project.ready',project.ready(data),ready)
            if not scheduler_only:
                page=dashboard()
                for key,value in expected.items():status(page,label,key,value)
        scenario('Initially pending',['first','independent'],{'first':'ready','independent':'ready','dependent':'blocked'})
        data['tasks']['first']['status']='running'
        scenario('First task running',[],{'first':'running','independent':'blocked','dependent':'blocked'})
        data['tasks']['first']['status']='verified'
        scenario('First task verified',['independent','dependent'],{'first':'verified','independent':'ready','dependent':'ready'})
        for audit_status in ('failed','checking'):
            (project.state/'audit.json').write_text(json.dumps({'status':audit_status}),encoding='utf8')
            scenario('Audit '+audit_status,[],{'first':'verified','independent':'audit-blocked','dependent':'audit-blocked'})
        assert not errors,'; '.join(errors)



CASES={'memory-iterables':memory_checks,'relative-imports':graph_checks,'project-readiness':readiness_checks}


def regression_summary(result):
    """Prioritize failing tests and exception details over ordinary test logs."""
    lines=[f'Ran {result.testsRun} tests; failures={len(result.failures)}, errors={len(result.errors)}']
    failures=result.failures+result.errors
    if not failures:return '\n'.join(lines+['OK'])
    for test,trace in failures[:6]:
        trace=trace.split('\nStdout:',1)[0].split('\nStderr:',1)[0].strip()
        rows=trace.splitlines()
        # Preserve the last source frame, assertion expression and error; bound noisy values.
        frame=next((i for i in range(len(rows)-1,-1,-1) if rows[i].lstrip().startswith('File "')),None)
        detail=' '.join(x.strip() for x in rows[frame+1:] if x.strip()) if frame is not None else ' '.join(rows)
        location=rows[frame].strip() if frame is not None else ''
        # Retain the last exception or diff if the assertion expression is long.
        if len(detail)>250:detail=detail[:120]+' ... '+detail[-120:]
        lines.append(f'FAIL {test.id()}: {detail}')
        if location and len(failures)<=2:lines.append(location)
    if len(failures)>6:lines.append(f'{len(failures)-6} additional failed tests omitted')
    return '\n'.join(lines)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case',choices=CASES);p.add_argument('mode',choices=('regression','acceptance','all','scheduler'));p.add_argument('--workspace',type=Path,required=True);a=p.parse_args()
    # Frozen driver runs outside candidate, but imports candidate modules.
    sys.path.insert(0,str(a.workspace.resolve(strict=True)))
    if a.mode=='scheduler' and a.case!='project-readiness':p.error('Scheduler check requires project-readiness')
    regression_failed=False
    if a.mode in ('regression','all','scheduler'):
        suite=unittest.defaultTestLoader.loadTestsFromNames(['test_project_graph','test_project_upgrade','test_solution_memory'])
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            result=unittest.TextTestRunner(stream=io.StringIO(),verbosity=1).run(suite)
        print(regression_summary(result),flush=True)
        regression_failed=not result.wasSuccessful()
    if a.mode in ('acceptance','all','scheduler'):
        try:
            if a.mode=='scheduler':readiness_checks(scheduler_only=True)
            else:CASES[a.case]()
        except (AssertionError,TypeError) as exc:
            print('ACCEPTANCE FAILED:',type(exc).__name__,str(exc),flush=True);return 2 if regression_failed else 1
        print('ACCEPTANCE PASSED:',a.case,flush=True)
    return 2 if regression_failed else 0

if __name__=='__main__':sys.exit(main())
