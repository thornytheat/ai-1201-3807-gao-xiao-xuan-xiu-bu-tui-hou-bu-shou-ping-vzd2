def test_imminent_add_drop_is_reserved_without_exceeding_discipline_quota(desk, payload, principal):
    current = desk.query(payload, principal)
    offered = current['add_drop_slate']
    assert offered[0]['id'] == 'seminar-001'
    assert current['selection']['deadline_reserved'] == 'seminar-001'
    disciplines = [result['evidence']['discipline'] for result in offered]
    bands = [result['evidence']['meeting_band'] for result in offered]
    assert disciplines == ['visual-research', 'service-design']
    assert len(set(bands)) == len(bands)
    assert 'fri-p4' not in bands
    assert sum(current['selection']['discipline_counts'].values()) == len(offered)
