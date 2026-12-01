from datetime import datetime, timezone
from dataclasses import replace
from .contracts import InputProblem, Request, checked_facts, instant, key, tokenize


def parse(payload, fields, *, clock=None):
    if not isinstance(payload, dict):
        raise InputProblem('expected_object', 'request')
    allowed = {'text', 'subject', 'faculty', 'at', 'facts', 'limit', 'conversation', 'request_id'}
    if extra := sorted(payload.keys() - allowed):
        raise InputProblem('unknown_request_field', extra[0])
    text = payload.get('text', '')
    if not isinstance(text, str) or len(text) > 1000:
        raise InputProblem('invalid_query_length', 'text')
    scope = key(payload.get('faculty'), 'faculty')
    subject = key(payload.get('subject'), 'subject')
    at = instant(payload['at']) if 'at' in payload else (clock or datetime.now(timezone.utc))
    limit = payload.get('limit', 5)
    if type(limit) is not int or not 1 <= limit <= 30:
        raise InputProblem('limit_out_of_range', 'limit')
    conversation = payload.get('conversation')
    request_id = payload.get('request_id')
    if conversation is not None:
        key(conversation, 'conversation')
    if request_id is not None:
        key(request_id, 'request_id')
    facts = checked_facts(payload.get('facts', {}), fields)
    apply_operational_fact_limits(facts, at)
    return Request(
        text, subject, scope, at, tokenize(text),
        facts,
        limit, conversation, request_id,
    )


def with_context(current, earlier_text):
    inherited = tuple(term for term in tokenize(earlier_text) if not term.excluded)
    return replace(current, terms=(*inherited, *current.terms))


def eligible_terms(request):
    forbidden = {term.value for term in request.terms if term.excluded}
    included = tuple(dict.fromkeys(term.value for term in request.terms if not term.excluded))
    return tuple(part for part in included if part not in forbidden), forbidden


def apply_operational_fact_limits(facts, moment):
    credits_left = facts.get('credits_left')
    if credits_left is not None and not 0 <= credits_left <= 30:
        raise InputProblem('outside_credits_left_range', 'credits_left')
    discipline_cap = facts.get('discipline_cap')
    if discipline_cap is not None and not 1 <= discipline_cap <= 4:
        raise InputProblem('outside_discipline_cap_range', 'discipline_cap')
    credits = facts.get('credits_left')
    if credits is not None and (2 * credits) % 1:
        raise InputProblem('half_credit_increments_required', 'credits_left')
    if 'discipline_cap' in facts and not facts['discipline_cap'].is_integer():
        raise InputProblem('discipline_cap_is_count', 'discipline_cap')


def classified_intent(request):
    return 'plan-bound-elective' if request.facts.get('disciplines') else 'open-elective'
