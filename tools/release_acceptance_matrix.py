"""Offline acceptance of saved Agent results. No new model/map calls or false release claims.

Example: python -m tools.release_acceptance_matrix --accept low=results/result.json
Counterfactual overrides are diagnostics only; the source file is never changed or reissued.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from travel_agent import execution, journal, store


LIMITS={'max_daily_hours':12,'max_walk_km':30,'min_rest_minutes':180}


def read_override(raw):
    try:
        name,part=raw.split(':',1);key,text=part.split('=',1)
        if key=='strict_accessibility':
            if text.lower() not in ('true','false'):raise ValueError
            value=text.lower()=='true'
        else:
            value=float(text)
            if key not in LIMITS or not 0<=value<=LIMITS[key]:raise ValueError
            if key=='min_rest_minutes':
                if value!=int(value):raise ValueError
                value=int(value)
        return name,key,value
    except (ValueError,TypeError):
        raise argparse.ArgumentTypeError('Override format: CASE:max_daily_hours=5 (or max_walk_km, min_rest_minutes, strict_accessibility=true).')


def review_case(name,result,*,expect_accept,overrides=None):
    r=deepcopy(result);c=r.setdefault('constraints',{})
    overrides=overrides or {};c.update(overrides)
    issues=journal.release_problems(r);v=journal.overview(r)
    # Verify metadata per exact place, not per duplicated hotel night. The strict
    # PDF renderer still checks the actual bytes before output.
    places={};owners={}
    for day in v['days']:
        for item in day.get('items') or []:
            if item.get('type') not in ('attraction','food','restaurant','meal','hotel','accommodation'):continue
            key=(str(item.get('name') or ''),item.get('lng'),item.get('lat'))
            url=journal.image_url(item.get('journal_photo')) if item.get('photo_checked') is True else ''
            if not places.get(key):places[key]=url
            if url:
                if url in owners and owners[url]!=key:issues.append('不同地点复用了同一张实景图：'+key[0])
                owners[url]=key
    missing=[key[0] for key,url in places.items() if not url]
    if missing:issues.append('缺少已验证实景图的独立地点：'+'、'.join(missing[:8]))
    source_checked=result.get('release_checked') is True
    ready=not issues and source_checked and not overrides
    roundtrip=False
    if ready:
        with TemporaryDirectory(prefix='travel-acceptance-') as folder,patch.dict(os.environ,{'TRAVEL_AGENT_DATA':folder}):
            expected=execution.fingerprint(r)
            r.pop('_local_id',None)
            ok,reason=store.save_trip(r)
            saved=store.get_trip(r.get('_local_id','')) if ok else None
            if saved:
                restored=store.restore_result(saved)
                roundtrip=bool(restored.get('release_checked') and not journal.release_problems(restored) and execution.fingerprint(restored)==expected and journal.edition_id(restored)==journal.edition_id(result))
            if not roundtrip:issues.append('本机正式存档往返校验失败'+('：'+reason if not ok else ''));ready=False
    if overrides:
        status='反事实限制检查明确不通过' if issues else '反事实检查未发现硬冲突；不是重新生成的正式行程'
        passed=(not issues) if expect_accept else bool(issues)
    else:
        status='正式原件复核通过（非订单）' if ready else '不符合正式放行要求'
        passed=ready if expect_accept else not ready
        if not source_checked and not issues:issues.append('无此前真实正式放行记录')
    return {'case':name,'expected':'accept' if expect_accept else 'reject','passed':bool(passed),'status':status,
            'source_checked':source_checked,'formal_ready':bool(ready),'roundtrip':roundtrip,'counterfactual':overrides,
            'city':v['city'],'days':v['count'],'people':v['people'],'reference_total':v['total'],'budget_cap':v['cap'],
            'needs':{k:c.get(k) for k in (*LIMITS,'strict_accessibility')},'image_evidence':{'distinct_places':len(places),'verified_place_pointers':len(places)-len(missing)},'edition_id':journal.edition_id(r) if ready else None,
            'issues':list(dict.fromkeys(issues))}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--accept',action='append',default=[],metavar='CASE=RESULT_JSON')
    p.add_argument('--reject',action='append',default=[],metavar='CASE=RESULT_JSON')
    p.add_argument('--override',action='append',type=read_override,default=[],metavar='CASE:KEY=VALUE')
    p.add_argument('--report',type=Path,help='Write only the diagnostic JSON; never edits the original result.')
    args=p.parse_args(argv);overrides={}
    for name,key,value in args.override:overrides.setdefault(name,{})[key]=value
    rows=[];seen=set()
    for expected,items in ((True,args.accept),(False,args.reject)):
        for entry in items:
            if '=' not in entry:p.error('Specify CASE=RESULT_JSON')
            name,path=entry.split('=',1)
            if not name or name in seen:p.error('Case names must be unique and nonempty')
            seen.add(name)
            result=json.loads(Path(path).read_text('utf-8-sig'))
            rows.append(review_case(name,result,expect_accept=expected,overrides=overrides.get(name)))
    if not rows or set(overrides)-seen:p.error('Provide at least one result and only override listed cases')
    report={'mode':'本地已保存证据复核；未调用模型、地图或预订服务','passed':all(row['passed'] for row in rows),'cases':rows}
    if args.report:args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
