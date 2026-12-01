from dataclasses import replace
from .contracts import clean_time


def handover_facts(finding, request):
    catalog = finding.candidate.row['attributes']

    deadline = clean_time(catalog['add_deadline'], 'add_deadline')
    remaining_credits = request.facts['credits_left'] - catalog['credits']
    required = catalog.get('prerequisites', [])
    time_left = (deadline - request.at).total_seconds()/60
    urgency = 'confirm-before-adviser-review' if time_left <= 20 else 'compare-open-electives'
    prerequisites = sorted(set(required).intersection(request.facts.get('earned', ())))
    return dict(finding.facts, eligible_prerequisites=prerequisites, forfeits_at=deadline.isoformat(),
                remaining_credit_budget=remaining_credits, add_drop_instruction=urgency)



def attach_handover(finding, request):
    if not finding.eligible:
        return finding
    facts = handover_facts(finding, request)
    return replace(finding, facts=facts)


def explain_limits(findings):
    descriptions = []
    for inspected in findings:
        if not inspected.eligible:
            descriptions.append(inspected.reason)
    return tuple(sorted(set(descriptions)))


from datetime import timedelta


def proof_end(row, request):
    anchor = request.at
    expires = anchor + timedelta(minutes=20)
    event = 'desk-recheck-period'
    that = row.get('attributes', {})
    stops = [('valid_until', row.get('valid_until'), 'published-effective-window')]
    stops.append(('add_deadline', that.get('add_deadline'), 'add-drop-deadline'))
    for field, raw, explanation in stops:
        if raw is None:
            continue
        time = clean_time(raw, field)
        if time is None:
            return None, 'invalid_proof_expiry'
        if time < expires:
            expires, event = time, explanation
    if expires <= anchor:
        return None, event
    return expires, event


def validity_evidence(finding, request):
    if not finding.eligible:
        return finding
    closes, explanation = proof_end(finding.candidate.row, request)
    if closes is None:
        return replace(finding, eligible=False, reason=explanation, facts=None)
    payload = dict(finding.facts or {}, proof_expires=closes.isoformat(), proof_boundary=explanation)
    return replace(finding, facts=payload)
