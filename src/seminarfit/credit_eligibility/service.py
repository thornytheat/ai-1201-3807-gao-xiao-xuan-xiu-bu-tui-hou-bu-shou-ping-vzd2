from .handover import attach_handover, validity_evidence
from .contracts import Finding, clean_time, coverage, number, private_groups
from ..seminar_candidates.contracts import reachable


def admit(candidate, view, request, groups):
    row = candidate.row
    if candidate.identity in view.masked:
        return Finding(candidate, False, 'operational_hold')
    if not reachable(row, request):
        return Finding(candidate, False, 'outside_effective_scope')
    required = private_groups(row)
    if required and required.isdisjoint(groups):
        return Finding(candidate, False, 'restricted_material')
    attributes = row.get('attributes', {})
    reason, value, evidence = check(attributes, request.facts, request.at)
    if reason:
        return Finding(candidate, False, reason)
    return attach_handover(Finding(candidate, True, 'admissible', value, 'catalog', evidence), request)


def evaluate(candidates, view, request, groups):
    return [validity_evidence(admit(candidate, view, request, groups), request) for candidate in candidates]


def check(section, student, at):
    deadline = clean_time(section.get('add_deadline'), 'add_deadline')
    if deadline is None or deadline <= at:
        return 'add_drop_closed', None, None
    credits = number(section, 'credits', minimum=.5, maximum=12)
    if credits is None or credits > student.get('credits_left', 0):
        return 'insufficient_credit_budget', None, None
    requirements = section.get('prerequisites', [])
    if not isinstance(requirements, list) or any(not isinstance(r, str) for r in requirements) or not coverage(requirements, student.get('earned', ())):
        return 'prerequisite_missing', None, None
    band = section.get('meeting_band')
    if not isinstance(band, str) or not band or band in student.get('busy_bands', ()):
        return 'timetable_clash', None, None
    space = number(section, 'places', minimum=1, maximum=500)
    if space is None:
        return 'no_open_seats', None, None
    return None, (deadline - at).total_seconds() / 60, {'places': space, 'meeting_band': band,
                                                       'discipline': section.get('discipline'), 'credits': credits}



def duty_review(findings, request):
    count = {}
    for finding in findings:
        if not finding.eligible:
            count[finding.reason] = count.get(finding.reason, 0) + 1
    result = {'observed':len(findings), 'admissible':len(findings)-sum(count.values())}
    if result['admissible']:
        return result
    missing = []
    intake = request.facts
    if 'credits_left' not in intake:
        missing.append('credits_left')
    if 'earned' not in intake:
        missing.append('earned')
    if 'busy_bands' not in intake:
        missing.append('busy_bands')
    highest = min(count, key=lambda reason: (-count[reason], reason), default='no_live_candidate')
    result.update(top_blocker=highest, unresolved_fields=missing, operator_action='请核对可用学分、已修记录和占用时段')
    return result
