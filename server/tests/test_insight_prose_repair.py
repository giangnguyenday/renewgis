"""Provider repair rewrites invalid prose while leaving evidence/citations intact."""
import asyncio
from copy import deepcopy
import json

import pytest

from server import insights


def evidence():
    return {'id': 'TEST_ONLY', 'version': 'test-only', 'inputHash': 'TEST_ONLY_HASH',
            'inputs': [{'id': 'source-123'}], 'scope': 'administrative', 'method': {}, 'years': {},
            'coverage': {}, 'caveats': [], 'layerIds': ['source-123'],
            'metrics': [{'id': 'metric-456', 'sourceIds': ['source-123'], 'value': 12}],
            'comparison': {'unit': {}, 'province': {}, 'layers': []}}


def cards():
    result = [{'type': kind, 'title': 'Source evidence', 'text': 'Tentative comparison of mapped records.',
               'metricIds': ['metric-456'] if kind == 'observed' else [],
               'sourceIds': ['source-123'] if kind == 'observed' else [], 'caveats': [], 'nextCheck': ''}
              for kind in ('observed', 'possible_meaning', 'limits', 'next_check')]
    result[-1]['caveats'] = ['Do not treat missing coverage as zero.',
                            'Use only one source at a time when checking a specific hypothesis.']
    return result


def test_quantity_feedback_locates_all_invalid_caveats_but_not_citation_digits():
    with pytest.raises(insights.InsightError, match=r'cards\[3\]\.caveats\[0\].*zero') as caught:
        insights.validate_evidence_cards({'cards': cards()}, evidence())
    violations = caught.value.violations
    assert [item['path'] for item in violations] == ['cards[3].caveats[0]', 'cards[3].caveats[1]']
    assert [item['matched'] for item in violations] == [['zero'], ['one']]
    assert not any('source-123' in item['prose'] or 'metric-456' in item['prose'] for item in violations)


def test_targeted_model_repair_preserves_valid_text_citations_and_warning(monkeypatch):
    original = cards()
    frozen = deepcopy(original)
    violations = insights.prose_violations(original)
    captured = {}

    async def provider(client, request):
        captured.update(request)
        return json.dumps({'replacements': [
            {'path': 'cards[3].caveats[0]', 'text': 'Unavailable evidence cannot establish absence.'},
            {'path': 'cards[3].caveats[1]', 'text': 'Check each source independently when testing a specific hypothesis.'},
        ]}), 'TEST_ONLY_MODEL'

    monkeypatch.setattr(insights, '_request_output', provider)
    request = {'model': 'TEST_ONLY_MODEL', 'instructions': insights.SYSTEM,
               'input': json.dumps({'analysisSnapshot': evidence()}), 'text': {'format': {}}}
    repaired, _ = asyncio.run(insights.repair_prose(None, request, original, violations))
    validated = insights.validate_evidence_cards({'cards': repaired}, evidence())
    assert original == frozen, 'Do not mutate original provider output or cached evidence.'
    assert repaired[:3] == original[:3]
    assert repaired[-1]['caveats'] == ['Unavailable evidence cannot establish absence.',
                                      'Check each source independently when testing a specific hypothesis.']
    assert validated['cards'][0]['metricIds'] == ['metric-456']
    assert validated['cards'][0]['sourceIds'] == ['source-123']
    schema = captured['text']['format']['schema']
    assert schema['$defs']['ProseReplacement']['properties']['path']['enum'] == [item['path'] for item in violations]
    assert schema['properties']['replacements']['minItems'] == schema['properties']['replacements']['maxItems'] == 2
    supplied = json.loads(captured['input'])
    assert supplied['interpretationToRepair'] == original
    assert supplied['invalidProseFields'] == violations


@pytest.mark.parametrize('replacements', [
    [{'path': 'cards[3].caveats[0]', 'text': 'A warning.'}],
    [{'path': 'cards[3].caveats[0]', 'text': 'A warning.'}, {'path': 'cards[3].caveats[0]', 'text': 'A repeated path.'}],
    [{'path': 'cards[3].caveats[0]', 'text': ''}, {'path': 'cards[3].caveats[1]', 'text': 'A warning.'}],
    [{'path': 'cards[0].text', 'text': 'An unrelated change.'}, {'path': 'cards[3].caveats[1]', 'text': 'A warning.'}],
])
def test_incomplete_duplicate_empty_or_unrequested_repairs_are_rejected(monkeypatch, replacements):
    async def provider(client, request):
        return json.dumps({'replacements': replacements}), 'TEST_ONLY_MODEL'
    monkeypatch.setattr(insights, '_request_output', provider)
    request = {'instructions': insights.SYSTEM, 'input': '{}', 'text': {'format': {}}}
    with pytest.raises(insights.InsightError, match='preserve all required fields'):
        asyncio.run(insights.repair_prose(None, request, cards(), insights.prose_violations(cards())))


def test_generate_uses_single_targeted_retry_and_caches_only_fully_valid_output(monkeypatch, tmp_path):
    monkeypatch.setenv('OPENAI_API_KEY', 'TEST_ONLY_NOT_A_CREDENTIAL')
    monkeypatch.setenv('OPENAI_MODEL', 'TEST_ONLY_MODEL')
    monkeypatch.setattr(insights, 'RESULTS', tmp_path)
    monkeypatch.setattr(insights, 'catalog', lambda: {'sources': [{'id': 'source-123'}]})
    counts = {'interpretation': 0, 'repair': 0}

    async def first(client, request):
        counts['interpretation'] += 1
        return cards(), 'TEST_ONLY_MODEL'

    async def repair(client, request, original, violations):
        counts['repair'] += 1
        fixed = deepcopy(original)
        fixed[-1]['caveats'] = ['Unavailable evidence cannot establish absence.', 'Check each source independently.']
        return fixed, 'TEST_ONLY_MODEL'

    monkeypatch.setattr(insights, 'request_interpretation', first)
    monkeypatch.setattr(insights, 'repair_prose', repair)
    result = asyncio.run(insights.generate(evidence(), 'Test question'))
    assert counts == {'interpretation': 1, 'repair': 1}
    assert result['cards'][-1]['caveats'][0] == 'Unavailable evidence cannot establish absence.'
    assert len(list(tmp_path.glob('insight-*'))) == 1
    assert asyncio.run(insights.generate(evidence(), 'Test question')) == result
    assert counts == {'interpretation': 1, 'repair': 1}


def test_failed_repair_does_not_save_invalid_output(monkeypatch, tmp_path):
    monkeypatch.setenv('OPENAI_API_KEY', 'TEST_ONLY_NOT_A_CREDENTIAL')
    monkeypatch.setenv('OPENAI_MODEL', 'TEST_ONLY_MODEL')
    monkeypatch.setattr(insights, 'RESULTS', tmp_path)
    monkeypatch.setattr(insights, 'catalog', lambda: {'sources': []})
    async def first(client, request):
        return cards(), 'TEST_ONLY_MODEL'
    async def failed(client, request, original, violations):
        return original, 'TEST_ONLY_MODEL'
    monkeypatch.setattr(insights, 'request_interpretation', first)
    monkeypatch.setattr(insights, 'repair_prose', failed)
    with pytest.raises(insights.InsightError, match='numerical'):
        asyncio.run(insights.generate(evidence(), 'Test question'))
    assert not list(tmp_path.glob('insight-*'))
