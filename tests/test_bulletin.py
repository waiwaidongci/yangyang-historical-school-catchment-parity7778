import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service.application import Application
from service.domain import bulletin, workflow
from service.errors import ServiceError

REGISTER = {
    'edition': 'bulletin-register',
    'source': 'Poplar catchment extracts for pending verification',
    'entries': [
        {'id': 'bounds', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Basin Street',
         'kind': 'bounds', 'first': 1, 'last': 900, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'boundary book 9'},
        {'id': 'north-primary', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Basin Street',
         'kind': 'assignment', 'first': 1, 'last': 399, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'admissions p. 4',
         'school': 'north-primary'},
        {'id': 'south-primary', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Basin Street',
         'kind': 'assignment', 'first': 401, 'last': 900, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'admissions p. 5',
         'school': 'south-primary'},
        {'id': 'willow-bounds', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Willow Lane',
         'kind': 'bounds', 'first': 1, 'last': 400, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'boundary book 9'},
        {'id': 'willow-primary', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Willow Lane',
         'kind': 'assignment', 'first': 1, 'last': 400, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'admissions p. 6',
         'school': 'willow-primary'},
        {'id': 'cedar-bounds', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Cedar Row',
         'kind': 'bounds', 'first': 1, 'last': 100, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'boundary book 9'},
        {'id': 'cedar-primary', 'revision': 1, 'scope': 'poplar-neighborhood', 'street': 'Cedar Row',
         'kind': 'assignment', 'first': 1, 'last': 100, 'parity': 'both',
         'from': '2026-01-01', 'until': '2027-01-01', 'register': 'admissions p. 7',
         'school': 'willow-primary'},
    ],
}


class PendingBulletinTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Application(Path(folder.name) / 'bulletin.db', workflow.configure,
                               workflow.ACTIONS, workflow.REPLAY_ACTIONS)
        self.app.dispatch('stage-catchment-register', REGISTER)
        self.app.dispatch('publish-catchment-register', {'edition': REGISTER['edition'],
                                                         'expected_generation': 0})

    def file(self, ticket_id, number, street='Basin Street', day='2026-08-12', **changes):
        body = {'ticket': ticket_id, 'scope': 'poplar-neighborhood', 'street': street,
                'number': number, 'day': day, 'period': day[:7]}
        body.update(changes)
        return self.app.dispatch('record-verification-ticket', body)[0]

    def late(self, ticket_id, number, street='Basin Street', day='2026-08-12', **changes):
        changes.setdefault('received', '2026-12-04')
        return self.file(ticket_id, number, street=street, day=day, **changes)

    def publish(self, period='2026-08'):
        return self.app.dispatch('publish-pending-bulletin',
                                 {'scope': 'poplar-neighborhood', 'period': period})[0]

    def issue(self, revision=None, period='2026-08'):
        body = {'scope': 'poplar-neighborhood', 'period': period}
        if revision is not None:
            body['revision'] = revision
        return self.app.dispatch('read-pending-bulletin', body)[0]

    def read(self, ticket_id):
        return self.app.dispatch('read-verification-ticket', {'ticket': ticket_id})[0]

    def total(self, period='2026-08'):
        with self.app.storage.connection() as db:
            return bulletin._period_total(db, 'poplar-neighborhood', period)

    # -- one household, one report -------------------------------------------

    def test_two_tickets_for_one_day_and_address_add_one_household(self):
        first = self.file('t-001', 2)
        second = self.file('t-002', 2)
        self.assertEqual((first['state'], first['counted']), ('registered', True))
        self.assertEqual((second['state'], second['reason']), ('duplicate', 'duplicate_household'))
        self.assertEqual(second['duplicate_of'], 't-001')
        self.assertFalse(second['counted'])
        self.assertEqual(self.total(), 1)
        self.assertEqual(self.publish()['total'], 1)

    def test_same_address_on_another_day_is_another_household(self):
        self.file('t-001', 2, day='2026-08-12')
        self.file('t-002', 2, day='2026-08-13')
        roster = self.app.dispatch('list-verification-tickets',
                                   {'scope': 'poplar-neighborhood', 'period': '2026-08'})[0]
        self.assertEqual([row['state'] for row in roster['tickets']],
                         ['registered', 'registered'])
        self.assertEqual([row['household_number'] for row in roster['tickets']], [1, 2])

    def test_retry_is_idempotent_and_changed_input_conflicts(self):
        first = self.file('t-001', 2)
        retry = self.file('t-001', 2)
        self.assertEqual((first['created'], retry['created']), (True, False))
        self.assertEqual(retry['state'], 'registered')
        with self.assertRaises(ServiceError) as caught:
            self.file('t-001', 4)
        self.assertEqual(caught.exception.code, 'ticket_conflict')

    def test_malformed_application_is_retained_for_reading_back_the_reason(self):
        request = {'ticket': 'bad-001', 'scope': 'poplar-neighborhood', 'street': 'Basin Street',
                   'number': 0, 'day': '2026-08-12', 'period': '2026-08'}
        turned_away = self.app.dispatch('record-verification-ticket', request)[0]
        self.assertEqual(turned_away['state'], 'rejected')
        self.assertIn('number must be an integer', turned_away['reason'])
        reread = self.read('bad-001')
        self.assertEqual((reread['state'], reread['reason']),
                         ('rejected', turned_away['reason']))
        self.assertEqual((reread['scope'], reread['period']), ('poplar-neighborhood', '2026-08'))
        self.assertFalse(reread['counted'])
        replay = self.app.dispatch('record-verification-ticket', request)[0]
        self.assertEqual((replay['state'], replay['created']), ('rejected', False))
        with self.assertRaises(ServiceError) as caught:
            self.app.dispatch('record-verification-ticket', request | {'number': 2})
        self.assertEqual(caught.exception.code, 'ticket_conflict')

    # -- what the bulletin prints ---------------------------------------------

    def test_district_total_is_verbatim_and_a_lone_small_cell_is_withheld(self):
        self.file('t-001', 2)
        published = self.publish()
        self.assertEqual((published['total'], published['district_total']), (1, 1))
        self.assertEqual(published['street_table']['status'], 'withheld')
        self.assertEqual(published['school_table']['status'], 'withheld')
        self.assertFalse(self.file('t-002', 2)['counted'])

    def test_a_street_can_be_exact_while_only_the_school_side_is_widened(self):
        for index, number in enumerate((2, 4, 6, 8), 1):
            self.file(f't-00{index}', number)
        self.file('t-005', 402)  # south-primary, a single household
        published = self.publish()
        self.assertEqual(published['total'], 5)
        self.assertEqual(published['street_table']['status'], 'published')
        self.assertEqual(published['street_table']['cells'],
                         [{'name': 'basin street', 'count': 5, 'status': 'exact'}])
        schools = {cell['name']: cell for cell in published['school_table']['cells']}
        self.assertEqual(published['school_table']['status'], 'published')
        self.assertEqual(schools['north-primary']['status'], 'suppressed')
        self.assertEqual(schools['south-primary']['status'], 'suppressed')
        self.assertIsNone(schools['south-primary']['count'])

    def test_a_school_can_be_exact_while_only_the_street_side_is_widened(self):
        for index, number in enumerate((2, 4, 6, 8, 10), 1):
            self.file(f't-00{index}', number, street='Willow Lane')
        self.file('t-006', 2, street='Cedar Row')
        published = self.publish()
        self.assertEqual(published['total'], 6)
        self.assertEqual(published['school_table']['status'], 'published')
        self.assertEqual(published['school_table']['cells'],
                         [{'name': 'willow-primary', 'count': 6, 'status': 'exact'}])
        self.assertEqual(published['street_table']['status'], 'published')
        streets = {cell['name']: cell for cell in published['street_table']['cells']}
        self.assertEqual(streets['willow lane']['status'], 'suppressed')
        self.assertEqual(streets['cedar row']['status'], 'suppressed')
        self.assertIsNone(streets['cedar row']['count'])

    def test_no_pending_households_is_reported_as_zero(self):
        published = self.publish(period='2026-09')
        self.assertEqual((published['published'], published['total']), (True, 0))
        self.assertEqual(published['street_table'],
                         {'status': 'published', 'cells': [], 'suppressed': 0})

    def test_a_period_cannot_be_published_twice(self):
        self.publish()
        with self.assertRaises(ServiceError) as caught:
            self.publish()
        self.assertEqual(caught.exception.code, 'bulletin_exists')

    # -- supplements ---------------------------------------------------------

    def test_late_application_stays_in_its_original_period_and_supplements_it(self):
        for index, number in enumerate((2, 4, 6), 1):
            self.file(f't-00{index}', number, period='2026-07')
        base = self.publish(period='2026-07')
        self.assertEqual((base['revision'], base['total'], base['district_total']), (0, 3, 3))
        late = self.late('t-010', 8, day='2026-07-20', period='2026-07')
        self.assertEqual(late['period'], '2026-07')
        self.assertTrue(late['late'])
        self.assertEqual(late['supplement']['published'], True)
        self.assertEqual(late['supplement']['revision'], 1)
        issue = self.issue(revision=1, period='2026-07')
        self.assertEqual((issue['total'], issue['district_total']), (1, 4))
        self.assertEqual(issue['reprinted'], base)
        self.assertEqual(self.issue(period='2026-07'), issue)

    def test_late_application_is_not_counted_in_the_month_it_arrived(self):
        self.file('t-001', 2, period='2026-07')
        self.publish(period='2026-07')
        self.late('t-002', 4, day='2026-07-21', period='2026-07')
        august = self.publish(period='2026-08')
        self.assertEqual(august['total'], 0)
        self.assertEqual(self.total('2026-07'), 2)
        self.assertEqual(self.total('2026-08'), 0)

    def test_supplement_adds_only_households_new_since_the_previous_issue(self):
        for index, number in enumerate((2, 4, 6), 1):
            self.file(f't-00{index}', number)
        base = self.publish()
        first = self.late('t-004', 8)
        second = self.late('t-005', 10)
        self.assertEqual(first['supplement']['revision'], 1)
        self.assertEqual(second['supplement']['revision'], 2)
        one = self.issue(revision=1)
        two = self.issue(revision=2)
        self.assertEqual((one['total'], one['district_total']), (1, 4))
        self.assertEqual((two['total'], two['district_total']), (1, 5))
        self.assertEqual(two['reprinted'], one)
        self.assertEqual(one['reprinted'], base)
        self.assertEqual(sum(issue['total'] for issue in (base, one, two)), 5)
        self.assertEqual(self.app.dispatch('supplement-pending-bulletin',
                                           {'scope': 'poplar-neighborhood',
                                            'period': '2026-08'})[0]['reason'],
                         'no_new_households')

    def test_automatic_supplement_waits_for_a_late_application(self):
        for index, number in enumerate((2, 4, 6), 1):
            self.file(f't-00{index}', number)
        base = self.publish()
        on_time = self.file('t-004', 8)
        self.assertNotIn('supplement', on_time)
        self.assertEqual(self.issue(), base)
        self.late('t-005', 10, day='2026-08-13')
        latest = self.issue()
        self.assertEqual(latest['revision'], 1)
        self.assertEqual(latest['total'], 2)  # t-004 and the late t-005
        self.assertEqual(latest['district_total'], 5)

    def test_supplement_requires_the_current_revision(self):
        self.publish()
        with self.assertRaises(ServiceError) as caught:
            self.app.dispatch('supplement-pending-bulletin',
                              {'scope': 'poplar-neighborhood', 'period': '2026-08',
                               'expected_revision': 1})
        self.assertEqual(caught.exception.code, 'bulletin_moved')
        self.assertEqual(self.app.dispatch('supplement-pending-bulletin',
                                           {'scope': 'poplar-neighborhood', 'period': '2026-08',
                                            'expected_revision': 0})[0]['reason'],
                         'no_new_households')

    def test_supplement_before_the_period_has_an_issue_is_refused(self):
        with self.assertRaises(ServiceError) as caught:
            self.app.dispatch('supplement-pending-bulletin',
                              {'scope': 'poplar-neighborhood', 'period': '2026-08'})
        self.assertEqual(caught.exception.code, 'bulletin_missing')

    # -- reading a ticket back ---------------------------------------------

    def test_ticket_reads_the_exact_figure_when_it_was_printed(self):
        for index, number in enumerate((2, 4, 6), 1):
            self.file(f't-00{index}', number)
        self.publish()
        self.assertEqual(self.read('t-001')['street_publication'],
                         {'status': 'published', 'count': 3})
        self.assertEqual(self.read('t-003')['school_publication'],
                         {'status': 'published', 'count': 3})
        self.assertEqual(self.read('t-002')['household_number'], 2)
        self.assertEqual(self.read('t-001')['household_number'], 1)

    def test_ticket_reports_a_withheld_figure_without_disclosing_it(self):
        self.file('t-001', 2)
        self.publish()
        late = self.late('t-002', 4, day='2026-08-13')
        self.assertEqual(late['street_publication'], {'status': 'withheld'})
        self.assertTrue(late['counted'])
        self.assertNotIn('count', late['street_publication'])

    def test_duplicate_ticket_reports_the_duplicate_and_no_figure(self):
        self.file('t-001', 2)
        duplicate = self.file('t-002', 2)
        self.assertEqual(duplicate['street_publication'],
                         {'status': 'duplicate_household'})
        self.assertIsNone(duplicate['bulletin'])

    # -- concurrency ---------------------------------------------------------

    def test_four_concurrent_late_applications_are_answered_within_200_milliseconds(self):
        for number in range(2, 42, 2):
            self.file(f'seed-{number}', number)
        self.publish()
        requests = [('c-01', 700, 'Basin Street'), ('c-02', 702, 'Basin Street'),
                    ('c-03', 2, 'Willow Lane'), ('c-04', 4, 'Willow Lane')]

        def send(request):
            began = time.perf_counter()
            result = self.late(*request, day='2026-08-20', received='2026-12-06')
            return time.perf_counter() - began, result

        with ThreadPoolExecutor(max_workers=4) as pool:
            answered = list(pool.map(send, requests))
        for elapsed, result in answered:
            self.assertLess(elapsed, 0.2)
            self.assertEqual(result['state'], 'registered')
            self.assertTrue(result['supplement']['published'])
        self.assertEqual(self.total(), 20 + 4)
        self.assertEqual({result['school'] for _, result in answered},
                         {'south-primary', 'willow-primary'})
        self.assertEqual({result['street'] for _, result in answered},
                         {'basin street', 'willow lane'})

    # -- combining issues ----------------------------------------------------

    def insert_household(self, ticket_id, street, number, day, school, period, number_in_period):
        with self.app.storage.connection() as db:
            db.execute('''INSERT INTO verification_request
                (ticket,scope,street,number,day,school,period,received,household,state,
                 reason,duplicate_of,household_number,fingerprint)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                       (ticket_id, 'poplar-neighborhood', street, number, day, school,
                        period, day, f'{ticket_id}-household', 'registered', None, None,
                        number_in_period, 'ignored'))

    def test_combining_every_issue_does_not_pin_a_one_household_cell(self):
        for period in ('2026-05', '2026-06', '2026-07'):
            for index in range(4):
                self.insert_household(f'{period}-basin-{index}', 'Basin Street', index * 2 + 2,
                                      f'{period}-10', 'north-primary', period, index + 1)
            self.insert_household(f'{period}-willow', 'Willow Lane', 1,
                                  f'{period}-11', 'willow-primary', period, 5)
            published = self.publish(period=period)
            self.assertEqual(published['total'], 5)
            self.assertEqual(published['district_total'], 5)
            streets = {cell['name']: cell for cell in published['street_table']['cells']}
            self.assertEqual({cell['status'] for cell in streets.values()}, {'suppressed'})
            self.assertEqual({cell['count'] for cell in streets.values()}, {None})
            schools = {cell['name']: cell for cell in published['school_table']['cells']}
            self.assertEqual({cell['status'] for cell in schools.values()}, {'suppressed'})
            self.assertEqual({cell['count'] for cell in schools.values()}, {None})
        self.assertEqual(sum(self.issue(period=period)['district_total']
                             for period in ('2026-05', '2026-06', '2026-07')), 15)


class BulletinCompositionTests(unittest.TestCase):
    def test_small_cells_are_suppressed_with_a_second_ambiguous_cell(self):
        result = bulletin.compose({'a': 1, 'b': 9})
        self.assertEqual((result['hidden'], result['status']), (('a', 'b'), 'published'))

    def test_one_or_two_one_household_cells_cannot_be_published(self):
        self.assertEqual(bulletin.compose({'a': 1})['status'], 'withheld')
        self.assertEqual(bulletin.compose({'a': 1, 'b': 1})['status'], 'withheld')

    def test_exact_cells_stay_exact(self):
        result = bulletin.compose({'a': 3, 'b': 4})
        self.assertEqual((result['hidden'], result['status']), ((), 'published'))

    def test_a_small_cell_plus_two_neighbours_stays_ambiguous(self):
        result = bulletin.compose({'a': 1, 'b': 2, 'c': 7})
        self.assertEqual((result['hidden'], result['status']), (('a', 'b'), 'published'))

    def test_empty_table_publishes_as_empty(self):
        self.assertEqual(bulletin.compose({})['status'], 'published')


if __name__ == '__main__':
    unittest.main()
