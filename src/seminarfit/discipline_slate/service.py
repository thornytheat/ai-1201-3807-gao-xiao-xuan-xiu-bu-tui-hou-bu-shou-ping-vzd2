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


# 首屏交接保留窗口：距截止半小时内的课单独保底，避免临期空位作废。
IMMINENT_WINDOW_MINUTES = 30
# 距截止不足二十分钟的入选课必须优先交接，且其交接窗口过期即拒绝签收。
URGENT_HANDOVER_MINUTES = 20


def rank(sections, request, metadata, runtime):
    # 相关性排序只负责常规课；临期课另走保底通道，互不挤占首屏名额。
    by_relevance = sorted(sections, key=lambda x: (-x.candidate.strength, -x.facts['places'], x.candidate.identity))
    imminent = [x for x in by_relevance if x.operational < IMMINENT_WINDOW_MINUTES]
    anchor = min(imminent, key=lambda item: (item.operational, item.candidate.identity), default=None)

    cap = int(request.facts.get('discipline_cap', 2))
    cap = min(4, max(1, cap))
    page = []
    bands = set()
    categories = Counter()
    reserved = set()

    def admit(section):
        area = category(section, 'discipline')
        band = section.facts['meeting_band']
        if band in bands or categories[area] >= cap:
            return False
        bands.add(band)
        categories[area] += 1
        page.append(section)
        return True

    # 先锁定最早截止的临期课：它占首屏第一个交接位，但仍计入同领域上限。
    if anchor is not None:
        admit(anchor)
        reserved.add(anchor.candidate.identity)

    # 再按相关性补常规课，直到补满首屏；保底课与高相关常规课因此同时保留。
    for section in by_relevance:
        if len(page) >= request.limit:
            break
        if section.candidate.identity in reserved:
            continue
        admit(section)

    urgent_sections = sorted(
        (section for section in page if section.operational < URGENT_HANDOVER_MINUTES),
        key=lambda section: (section.operational, section.candidate.identity),
    )
    measures = {
        'deadline_reserved': anchor.candidate.identity if anchor else None,
        'urgent_handover': [section.candidate.identity for section in urgent_sections],
        'discipline_counts': dict(categories),
    }
    return page, measures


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
