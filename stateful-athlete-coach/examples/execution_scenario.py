"""Synthetic partial lesson with two sources; never a training prescription."""
import argparse
import json
from pathlib import Path
from scenario import Scenario, record, decision, evidence


def run(workspace):
    s=Scenario(workspace).setup()
    def current():
        lesson=s.engine.context()['active_plan']['sessions'][0]
        return {key:lesson[key] for key in ('schedule_status','execution_outcome','record_ids')}
    try:
        warmup=record('warmup')
        warmup.update(summary='Synthetic athlete reports warmup only',metrics={'duration_minutes':3})
        s.call('log_training',{'record':warmup})
        raw_only=current()
        s.confirm_execution(['warmup'],outcome='partial')
        partial=current()
        second=record('watch')
        second.update(summary='Second source describing the same warmup',metrics={'duration_minutes':3.2})
        s.call('log_training',{'record':second})
        s.call('link_execution',dict(activity_id='activity-warmup',expected_activity_version=1,
            record_ids=['watch'],plan_id='phase-one',session_id='s1',expected_plan_version=3,
            decision=decision('d-late-source',[evidence('record:watch')])))
        s.call('set_execution_outcome',dict(plan_id='phase-one',session_id='s1',expected_plan_version=4,
            outcome='aborted',record_ids=['warmup','watch'],basis='user_statement',
            report='Synthetic athlete explicitly confirms stopping after warmup',
            decision=decision('d-aborted',[evidence('record:warmup'),evidence('record:watch')])))
        view=s.engine.context()
        return dict(synthetic=True,raw_only=raw_only,explicit_partial=partial,final=current(),
            activity_count=view['data']['activity_count'],
            sources=view['active_plan']['sessions'][0]['activities'][0]['record_ids'],
            quantities='Source measurements preserved separately; not summed',audit=s.engine.audit())
    finally:
        s.engine.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    print(json.dumps(run(parser.parse_args().workspace),ensure_ascii=False,indent=2))
