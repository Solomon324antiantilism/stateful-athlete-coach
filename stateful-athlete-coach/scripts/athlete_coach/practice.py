"""Validate observed practice descriptions without inferring training efficacy."""
from datetime import date
from .schema import ValidationError

UNITS = {'distance': {'m','km'}, 'duration': {'s','min'}, 'pace': {'s/km','min/km'},
         'speed': {'m/s','km/h'}, 'heart_rate': {'bpm'}, 'lactate': {'mmol/L'}}


def validate_practice(node):
    practice = node.get('practice')
    if not practice:
        return
    for item in practice['items']:
        if item['topic'] == 'athlete_level' and 'as_of' not in item:
            raise ValidationError('athlete level requires as_of date or explicit unknown')
        if 'as_of' in item and item['as_of'] != 'unknown':
            try:
                if date.fromisoformat(item['as_of']).isoformat() != item['as_of']:
                    raise ValueError()
            except ValueError as exc:
                raise ValidationError('practice as_of must be ISO date or unknown') from exc
    segments = practice.get('segments', [])
    for field in ('id','order'):
        if len({s[field] for s in segments}) != len(segments):
            raise ValidationError('duplicate practice segment ' + field)
    for segment in segments:
        for quantity in segment['quantities']:
            if quantity['unit'] not in UNITS[quantity['metric']]:
                raise ValidationError('practice quantity unit does not match metric')
