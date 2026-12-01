from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from seminarfit.desk import Desk
from seminarfit.discipline_slate.contracts import Principal
from seminarfit.elective_preferences.contracts import InputProblem, instant


AT = datetime(2030, 6, 5, 14, 0, tzinfo=timezone.utc)
SCOPE = 'applied-sciences'
SUBJECT = 'preview-operator'
PRINCIPAL = Principal(SUBJECT, frozenset(('seminar-desk',)), True)


def seminar(identity, *, deadline, band, discipline, strength_terms=('design',)):
    return {
        'id': identity,
        'kind': 'seminar',
        'op': 'put',
        'body': {
            'label': f'Seminar {identity}',
            'text': 'design workshop',
            'scope': SCOPE,
            'attributes': {
                'add_deadline': deadline.strftime('%Y-%m-%dT%H:%M:%SZ'),
                'credits': 2,
                'prerequisites': ['VIS-101'],
                'meeting_band': band,
                'places': 4,
                'discipline': discipline,
            },
            'terms': list(strength_terms),
        },
    }


def opening(courses):
    return {'publication': 'custom-opening', 'expected_cursor': 0,
            'changes': [deepcopy(item) for item in courses]}


def request_payload(limit=3, cap=1):
    return {
        'text': 'design',
        'subject': SUBJECT,
        'faculty': SCOPE,
        'at': AT.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'facts': {
            'credits_left': 8,
            'earned': ['VIS-101'],
            'busy_bands': [],
            'disciplines': ['visual-research', 'service-design'],
            'discipline_cap': cap,
        },
        'limit': limit,
        'request_id': 'desk-preview',
    }


@pytest.fixture
def custom_desk(tmp_path):
    def build(courses):
        desk = Desk(tmp_path / 'custom.sqlite')
        desk.publish(opening(courses))
        return desk
    return build


def urgent_catalog():
    # urgent：距截止 15 分钟（不足 20 分钟），相关性弱但截止最早。
    urgent = seminar('urgent-1', deadline=AT + timedelta(minutes=15), band='mon-p1',
                     discipline='visual-research', strength_terms=())
    # 高相关常规课，截止远在 20 分钟之后。
    strong_a = seminar('strong-a', deadline=AT + timedelta(hours=2), band='tue-p2',
                       discipline='service-design')
    strong_b = seminar('strong-b', deadline=AT + timedelta(hours=2, minutes=5), band='wed-p3',
                       discipline='service-design')
    strong_c = seminar('strong-c', deadline=AT + timedelta(hours=2, minutes=10), band='thu-p4',
                       discipline='visual-research')
    return [urgent, strong_a, strong_b, strong_c]


def test_urgent_course_is_anchored_first_without_crowding_out_regular(custom_desk):
    desk = custom_desk(urgent_catalog())
    result = desk.query(request_payload(limit=3), PRINCIPAL)
    ids = [item['id'] for item in result['add_drop_slate']]
    # 最早截止的临期课锁第一位，最相关的常规课仍保留在首屏（cap=1，每领域各一）。
    assert ids[0] == 'urgent-1'
    assert 'strong-a' in ids
    assert len(ids) == 2
    assert result['selection']['deadline_reserved'] == 'urgent-1'
    assert result['selection']['urgent_handover'] == ['urgent-1']


def test_anchor_and_full_relevance_page_coexist_when_cap_allows(custom_desk):
    # 放宽领域上限后，保底 anchor 与尽可能多的高相关常规课同时留在首屏。
    desk = custom_desk(urgent_catalog())
    result = desk.query(request_payload(limit=4, cap=2), PRINCIPAL)
    ids = [item['id'] for item in result['add_drop_slate']]
    assert ids[0] == 'urgent-1'
    assert ids[1:] == ['strong-a', 'strong-b', 'strong-c']
    assert result['selection']['deadline_reserved'] == 'urgent-1'


def test_relevance_ordering_alone_keeps_expiring_seat_when_no_anchor_reservation(custom_desk):
    # 纯相关性排序会把临期课挤到末位，保底通道必须独立于相关性生效。
    courses = urgent_catalog()
    desk = custom_desk(courses)
    result = desk.query(request_payload(limit=2), PRINCIPAL)
    ids = [item['id'] for item in result['add_drop_slate']]
    assert ids == ['urgent-1', 'strong-a']


def test_half_hour_window_boundary_is_strictly_less_than_thirty(custom_desk):
    inside = seminar('at-twentynine', deadline=AT + timedelta(minutes=29), band='mon-p1',
                     discipline='visual-research', strength_terms=())
    outside = seminar('at-thirty', deadline=AT + timedelta(minutes=30), band='tue-p2',
                      discipline='service-design', strength_terms=())
    regular = seminar('regular-1', deadline=AT + timedelta(hours=3), band='wed-p3',
                      discipline='service-design')
    desk = custom_desk([inside, outside, regular])
    result = desk.query(request_payload(limit=3), PRINCIPAL)
    # 保底窗口严格小于 30 分钟：29 分钟入选 anchor，30 分钟整只走常规相关性通道。
    assert result['selection']['deadline_reserved'] == 'at-twentynine'
    assert [item['id'] for item in result['add_drop_slate']][0] == 'at-twentynine'


def test_anchor_in_same_discipline_does_not_evict_highest_relevance_regular(custom_desk):
    # 临期 anchor 与最强相关课同领域时，受 cap 约束只能二选一；
    # 但不同领域的最强相关常规课必须保留，验证两条通道互不挤占。
    urgent = seminar('urgent-same-area', deadline=AT + timedelta(minutes=12), band='mon-p1',
                     discipline='service-design', strength_terms=())
    top = seminar('top-relevance', deadline=AT + timedelta(hours=2), band='tue-p2',
                  discipline='service-design')
    other_area = seminar('other-area', deadline=AT + timedelta(hours=2), band='wed-p3',
                         discipline='visual-research')
    desk = custom_desk([urgent, top, other_area])
    result = desk.query(request_payload(limit=3, cap=1), PRINCIPAL)
    ids = [item['id'] for item in result['add_drop_slate']]
    assert ids[0] == 'urgent-same-area'
    assert 'other-area' in ids
    assert result['selection']['deadline_reserved'] == 'urgent-same-area'


def test_discipline_cap_is_respected_including_the_anchored_course(custom_desk):
    desk = custom_desk(urgent_catalog())
    result = desk.query(request_payload(limit=4, cap=1), PRINCIPAL)
    disciplines = [item['evidence']['discipline'] for item in result['add_drop_slate']]
    # 同领域不超过学生上限（cap=1），且 anchor 自身也计入该上限。
    assert len(disciplines) == len(set(disciplines))
    counts = result['selection']['discipline_counts']
    assert all(count == 1 for count in counts.values())
    assert len(result['add_drop_slate']) == 2


def test_closed_or_full_courses_are_never_offered(tmp_path):
    closed = seminar('closed-1', deadline=AT - timedelta(minutes=1), band='mon-p1',
                     discipline='visual-research')
    full = seminar('full-1', deadline=AT + timedelta(hours=1), band='tue-p2',
                   discipline='service-design')
    full['body']['attributes']['places'] = 0
    regular = seminar('open-1', deadline=AT + timedelta(hours=2), band='wed-p3',
                      discipline='service-design')
    desk = Desk(tmp_path / 'closed.sqlite')
    desk.publish(opening([closed, full, regular]))
    result = desk.query(request_payload(limit=5), PRINCIPAL)
    ids = {item['id'] for item in result['add_drop_slate']}
    assert ids == {'open-1'}
    assert result['reasons'].get('add_drop_closed') == 1
    assert result['reasons'].get('no_open_seats') == 1


def test_earliest_deadline_wins_among_multiple_imminent_courses(custom_desk):
    sooner = seminar('imminent-soon', deadline=AT + timedelta(minutes=10), band='mon-p1',
                     discipline='visual-research', strength_terms=())
    later = seminar('imminent-later', deadline=AT + timedelta(minutes=25), band='tue-p2',
                    discipline='service-design', strength_terms=())
    regular = seminar('regular-1', deadline=AT + timedelta(hours=3), band='wed-p3',
                      discipline='service-design')
    desk = custom_desk([sooner, later, regular])
    result = desk.query(request_payload(limit=3), PRINCIPAL)
    ids = [item['id'] for item in result['add_drop_slate']]
    # 半小时内的两节课中，截止最早的成为保底 anchor。
    assert ids[0] == 'imminent-soon'
    assert result['selection']['deadline_reserved'] == 'imminent-soon'
    assert result['selection']['urgent_handover'] == ['imminent-soon']


def test_twenty_minute_boundary_is_strictly_less_than(custom_desk):
    exactly_twenty = seminar('edge-20', deadline=AT + timedelta(minutes=20), band='mon-p1',
                             discipline='visual-research')
    under_twenty = seminar('edge-19', deadline=AT + timedelta(minutes=19), band='tue-p2',
                           discipline='service-design')
    desk = custom_desk([exactly_twenty, under_twenty])
    result = desk.query(request_payload(limit=2), PRINCIPAL)
    by_id = {item['id']: item for item in result['add_drop_slate']}
    assert by_id['edge-19']['evidence']['add_drop_instruction'] == 'confirm-before-adviser-review'
    assert by_id['edge-20']['evidence']['add_drop_instruction'] == 'compare-open-electives'
    assert result['selection']['urgent_handover'] == ['edge-19']


def test_expired_urgent_handover_is_rejected_but_other_choices_remain_signable(custom_desk):
    desk = custom_desk(urgent_catalog())
    result = desk.query(request_payload(limit=3), PRINCIPAL)
    ticket = result['receipt']
    windows = result['decision_window']['valid_by_choice']
    urgent_close = instant(windows['urgent-1'])

    # 回执在临期课窗口过期后仍可读取，其他有效课程仍可签收。
    reread = desk.receipt(ticket, SCOPE, PRINCIPAL, clock=urgent_close)
    assert reread['receipt'] == ticket
    signed = desk.handover(ticket, SCOPE, {'choice': 'strong-a'}, PRINCIPAL, clock=urgent_close)
    assert signed['seminar_choice'] == 'strong-a'

    # 临期课自身一旦过期即拒绝签收。
    with pytest.raises(InputProblem, match='handover_outside_current_proof_window'):
        desk.handover(ticket, SCOPE, {'choice': 'urgent-1'}, PRINCIPAL, clock=urgent_close)


def test_idempotent_replay_still_returns_receipt_after_urgent_window_closes(custom_desk, tmp_path):
    desk = custom_desk(urgent_catalog())
    payload = request_payload(limit=3)
    first = desk.query(payload, PRINCIPAL)
    urgent_close = instant(first['decision_window']['valid_by_choice']['urgent-1'])
    # 重新打开同一状态库（模拟跨时点复查），回执仍可读取，没有被整单作废。
    reopened = Desk(desk.editions.path)
    reread = reopened.receipt(first['receipt'], SCOPE, PRINCIPAL, clock=urgent_close)
    assert reread['receipt'] == first['receipt']
    # 同一幂等键回放仍复现当期决策，而不是因临期窗口过期而冲突。
    replayed = reopened.query(deepcopy(payload), PRINCIPAL)
    assert replayed == first
