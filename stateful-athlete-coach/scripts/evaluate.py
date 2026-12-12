#!/usr/bin/env python3
"""Offline evaluation ledger. This is not an athlete write interface."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from athlete_coach.evaluation import evaluate
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment',type=Path,required=True)
    parser.add_argument('operation',choices=['prepare','open-turn','close-turn','check','report'])
    parser.add_argument('input',type=Path)
    args=parser.parse_args()
    try:
        if args.input.stat().st_size>8_000_000:
            raise ValidationError('evaluation input exceeds byte limit')
        request=json.loads(args.input.read_text(encoding='utf-8-sig'))
        result,code=evaluate(args.experiment,args.operation,request)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
        return code
    except (ValidationError,Conflict,ValueError,OSError,sqlite3.Error,RecursionError) as error:
        print(json.dumps(dict(error=type(error).__name__,message=str(error)[:1200]),ensure_ascii=True),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
