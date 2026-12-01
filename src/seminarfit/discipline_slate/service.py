from collections import Counter
from .contracts import Selection, category, eligible, list_rejections


def selected_item(finding, *, citation=False):
    value = finding.candidate
    row = value.row
    output = {'id': value.identity, 'label': row['label'], 'channels': list(value.channels),
              'value': finding.operational, 'source': finding.source, 'evidence': finding.facts or {},
              'matched_terms': sorted(value.terms)}
    if citation:
        output['quote'] = row.get('text', '')
        output['span'] = row.get('attributes', {}).get('span')
    return output


def choose(findings, request, metadata, runtime):
    rejections = list_rejections(findings)
    approved = eligible(findings)
    ordered, measures = rank(approved, request, metadata, runtime)
    unique = []
    keys = set()
    for item in ordered:
        if item.candidate.identity in keys:
            continue
        keys.add(item.candidate.identity)
        unique.append(item)
        if len(unique) == request.limit:
            break
    evidence = dict(measures, eligible_count=len(approved), unique_selected=len(unique))
    return Selection(tuple(unique), rejections, evidence)


def decision_envelope(selection, request, view, retrieval):
    listed = [selected_item(finding, citation=False) for finding in selection.ordered]
    result = {
        'action': 'offer-elective-slate' if listed else 'open-adviser-review',
        'faculty': request.scope,
        'as_of': request.at.isoformat(),
        'generation': view.generation,
        'cursor': view.cursor,
        'safety_epoch': view.safety_epoch,
        'snapshot': view.digest,
        'add_drop_slate': listed,
        'reasons': selection.reasons,
        'selection': selection.evidence,
        'retrieval': retrieval,
    }
    return result


def rank(sections, request, metadata, runtime):
    sorted_sections = sorted(sections, key=lambda x: (-x.candidate.strength, -x.facts['places'], x.candidate.identity))
    imminent = [x for x in sorted_sections if x.operational <= 30]
    chosen = min(imminent, key=lambda item: (item.operational, item.candidate.identity), default=None)
    page = [chosen] if chosen else []
    bands = {chosen.facts['meeting_band']} if chosen else set()
    categories = Counter([category(chosen, 'discipline')]) if chosen else Counter()
    cap = int(request.facts.get('discipline_cap', 2))
    cap = min(4, max(1, cap))
    for section in sorted_sections:
        area = category(section, 'discipline')
        band = section.facts['meeting_band']
        if band in bands or categories[area] >= cap:
            continue
        bands.add(band)
        categories[area] += 1
        page.append(section)
        if len(page) >= request.limit:
            break
    return page, {'deadline_reserved': chosen.candidate.identity if chosen else None, 'discipline_counts': dict(categories)}


def review_offer(selection, request):
    offers = selection.ordered
    if not offers:
        return {'offered': 0, 'handover_ready': False, 'requires_review': sorted(selection.reasons)}
    inspected = set()
    duplicate_ids = set()
    state = []
    for selected in offers:
        evidence = selected.facts or {}
        bank = selected.candidate.identity
        if bank in inspected:
            duplicate_ids.add(bank)
        inspected.add(bank)
        operational_data = {}
        if 'remaining_credit_budget' in evidence:
            operational_data['student_credit_margin'] = evidence['remaining_credit_budget']
        if 'add_drop_instruction' in evidence:
            operational_data['registration_instruction'] = evidence['add_drop_instruction']
        if 'forfeits_at' in evidence:
            operational_data['registration_cutoff'] = evidence['forfeits_at']
        state.append({'choice':bank, 'availability_basis':selected.source, 'handover':operational_data})
    return {'offered':len(inspected), 'handover_ready':not duplicate_ids and all(item['handover'] for item in state),
            'first_action': state[0]['handover'].get('registration_cutoff'), 'offer_notes':state}



def verify_handover(decision):
    audit = decision['handover']
    choices = decision['add_drop_slate']
    if len(choices) != audit['offered']:
        raise OperationalResultError('receipt_choice_tally_conflict')
    records = audit.get('offer_notes', [])
    if [offer['choice'] for offer in records] != [choice['id'] for choice in choices]:
        raise OperationalResultError('confirmation_order_differs')
    if not choices:
        return {'can_confirm':False, 'policy': 'manual_review'}
    first = records[0]['handover']
    if 'student_credit_margin' not in first or 'registration_instruction' not in first:
        raise OperationalResultError('missing_student_credit_margin_or_registration_instruction')
    if not audit['handover_ready']:
        raise OperationalResultError('invalid_registration_cutoff_handover')
    return {'can_confirm':True, 'policy':'find-electives', 'receipt_field':'student_credit_margin',
            'primary':choices[0]['id'], 'registration_cutoff':first.get('registration_cutoff')}


class OperationalResultError(RuntimeError):
    """A choice and its acceptance evidence must agree before a receipt can be filed."""



def approval_deadline(decision):
    choices = decision['add_drop_slate']
    offer_limits = {}
    for item in choices:
        evidence = item.get('evidence', {})
        close = evidence.get('proof_expires')
        if not isinstance(close, str) or close <= decision['as_of']:
            raise OperationalResultError('seminar_proof_has_no_live_window')
        offer_limits[item['id']] = close
    return {'earliest_recheck_at':min(offer_limits.values(), default=None), 'valid_by_choice':offer_limits}
