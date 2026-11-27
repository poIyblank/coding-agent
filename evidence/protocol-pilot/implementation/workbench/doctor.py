"""Predeclared evidence-based rules. No LLM and no invented token savings."""
from collections import defaultdict
from .events import statistics

def diagnose(events):
    findings=[];runs=defaultdict(list)
    for e in events:runs[e['run_id']].append(e)
    for rid,es in runs.items():
        errors=[e for e in es if e['type'] in {'model_error','mcp_error'} or
                (e['type']=='tool_result' and not e['data']['result'].get('ok'))]
        if len(errors)>=2:
            findings.append(dict(run_id=rid,event_ids=[e['id'] for e in errors],type='repeated_errors',
                counters={'errors':len(errors)},interpretation='Несколько ошибок в одном запуске; причины нужно сверить по событиям.',
                proposal='Проверить настройки и схему инструмента; добавить ограничение повторных попыток.'))
        reads=defaultdict(list)
        for e in es:
            if e['type']=='tool_result' and e['data']['name']=='read_file' and e['data']['result'].get('ok'):
                result=e['data']['result'];reads[result.get('content')].append(e)
        for content,items in reads.items():
            if len(items)>=3:
                findings.append(dict(run_id=rid,event_ids=[e['id'] for e in items],type='repeated_unchanged_reads',
                    counters={'identical_reads':len(items)},interpretation='Одинаковое содержимое читалось несколько раз. Проверка после записи может быть уместной; это не доказательство лишней работы.',
                    proposal='Сопоставить с записями; повторно читать только после изменения или для проверки.'))
        loaded=[e for e in es if e['type']=='skill_loaded']
        writes=[e for e in es if e['type']=='tool_result' and e['data']['name']=='write_file' and e['data']['result'].get('ok')]
        if loaded and not writes and any(e['type']=='run_status' and e['data']['status']=='completed' for e in es):
            findings.append(dict(run_id=rid,event_ids=[e['id'] for e in loaded],type='skill_without_artifact',
                counters={'skill_loads':len(loaded),'writes':0},interpretation='Скилл загружен, но файл не создан; для устного ответа это может быть нормально.',
                proposal='Проверить, требовал ли запрос файл; если да — добавить проверку артефакта.'))
    return dict(statistics=statistics(events),findings=findings,doctor_usage={'model_calls':0,'input_tokens':0,'output_tokens':0},
                limitations=['Правила выявляют возможные проблемы, не доказывают бесполезность вызовов.',
                             'Экономия токенов не оценивается. При неполном usage точный расход неизвестен.'])
