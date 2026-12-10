"""Count pending-verification households and release disclosure-safe bulletins.

Every lookup application carries a ticket number (单号).  A household is one
address on one day, so two tickets for the same day and address add a single
pending household; the later ticket is returned with the duplicate reason and
which ticket it repeats.  Malformed applications are likewise kept by ticket
number so an applicant can read the reason back.

A bulletin for a period prints the district total verbatim and carries every
earlier issue's numbers unchanged.  A supplement only adds households that
arrived after the previous issue and never rewrites what was already printed;
late applications therefore stay with their original period.

Street and school tables are decided independently: a figure of one or two
households is withheld, together with the smallest further cell needed to keep
the hidden total ambiguous.  If a whole table cannot be released safely it is
withheld while the other table and the totals are still published.  Only the
households of one issue are ever tabulated, never running totals, so combining
all issues does not recover a withheld one- or two-household cell.  A ticket
never reports a figure that its issue did not print.
"""
import re

from ..codec import payload_hash
from ..errors import ServiceError
from . import intake, projection, semantics

TICKET = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z')
SMALL = 3
UNASSIGNED = 'unassigned'
REGISTERED = 'registered'
DUPLICATE = 'duplicate'
DUPLICATE_REASON = 'duplicate_household'
REJECTED = 'rejected'
EXACT = 'exact'
SUPPRESSED = 'suppressed'
PUBLISHED = 'published'
WITHHELD = 'withheld'
REPRINT_DEPTH = 16


def ticket(value, field='ticket'):
    """A ticket number, unique across the counter and safe in a URL path."""
    if not isinstance(value, str) or not TICKET.fullmatch(value):
        raise ValueError(f'{field} must be 1–64 ticket characters')
    return value


def period(value, field='period'):
    """A reporting month, always derived from the application day."""
    if not isinstance(value, str) or len(value) != 7:
        raise ValueError(f'{field} must be a reporting month such as 2026-09')
    try:
        start = intake.calendar(value + '-01', field)
    except ValueError as problem:
        raise ValueError(f'{field} must be a reporting month such as 2026-09') from problem
    if start.isoformat() != value + '-01':
        raise ValueError(f'{field} must be a reporting month such as 2026-09')
    return value


def day(value, field='day'):
    return intake.calendar(value, field).isoformat()


def setup(db):
    db.execute('''CREATE TABLE IF NOT EXISTS verification_request(
        ticket TEXT PRIMARY KEY, scope TEXT NOT NULL, street TEXT NOT NULL,
        number INTEGER NOT NULL, day TEXT NOT NULL, school TEXT,
        period TEXT NOT NULL, received TEXT NOT NULL, household TEXT NOT NULL,
        state TEXT NOT NULL, reason TEXT, duplicate_of TEXT,
        household_number INTEGER, fingerprint TEXT NOT NULL,
        bulletin INTEGER, release INTEGER,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID''')

    db.execute('CREATE INDEX IF NOT EXISTS verification_period '
               'ON verification_request(scope,period,state)')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS verification_number '
               'ON verification_request(scope,period,household_number) '
               'WHERE household_number IS NOT NULL')
    db.execute('''CREATE TABLE IF NOT EXISTS verification_rejection(
        ticket TEXT PRIMARY KEY, reason TEXT NOT NULL, fingerprint TEXT NOT NULL,
        scope TEXT, period TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID''')
    db.execute('''CREATE TABLE IF NOT EXISTS pending_bulletin(
        id INTEGER PRIMARY KEY, scope TEXT NOT NULL, period TEXT NOT NULL,
        revision INTEGER NOT NULL, kind TEXT NOT NULL,
        total INTEGER NOT NULL, district_total INTEGER NOT NULL,
        street_status TEXT NOT NULL, school_status TEXT NOT NULL,
        previous INTEGER REFERENCES pending_bulletin(id),
        recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(scope,period,revision)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS pending_bulletin_cell(
        bulletin INTEGER NOT NULL REFERENCES pending_bulletin(id),
        dimension TEXT NOT NULL, name TEXT NOT NULL,
        count INTEGER NOT NULL, published TEXT NOT NULL,
        PRIMARY KEY(bulletin,dimension,name)
    ) WITHOUT ROWID''')


def household_key(scope, when, street, number):
    return '\x1f'.join((scope, when, street, str(number)))


def resolve_school(db, scope, street, number, when):
    """Take the uniquely assigned school for the address, if the register has one."""
    version = projection.head(db)
    if version == 0:
        return None
    located = semantics.search(projection.view(db, version, scope),
                               {'street': street, 'day': when, 'number': number})
    schools = {row['school'] for row in located['matches']}
    if located['outcome'] == 'catchment_located' and len(schools) == 1:
        return next(iter(schools))
    return None


def directory(value):
    """Best-effort scope, period and day index, retained for rejected tickets too."""
    found = {'scope': None, 'period': None, 'day': None}
    if not isinstance(value, dict):
        return found
    scope = value.get('scope')
    if isinstance(scope, str) and intake.KEY.fullmatch(scope):
        found['scope'] = scope
    when = value.get('day')
    if isinstance(when, str):
        try:
            found['day'] = intake.calendar(when, 'day').isoformat()
        except ValueError:
            found['day'] = None
    label = value.get('period')
    if label is not None:
        try:
            found['period'] = intake.identifier(label, 'period')
        except ValueError:
            found['period'] = None
    if found['period'] is None and found['day'] is not None:
        found['period'] = found['day'][:7]
    return found


def validate(data):
    """Return the stored shape, or raise ValueError for a rejected application."""
    if not isinstance(data, dict):
        raise ValueError('request must be an object')
    found = directory(data)
    if found['scope'] is None:
        raise ValueError('scope must be a lowercase identifier')
    if found['day'] is None:
        raise ValueError('day must be a valid calendar date')
    if found['period'] is None:
        raise ValueError('period must be a lowercase identifier')
    street = semantics.address(data.get('street'))
    number = intake.integer(data.get('number'), 'number', 1, 100000)
    when = found['day']
    received = day(data.get('received'), 'received') if data.get('received') is not None else when
    if received < when:
        raise ValueError('received must not be earlier than day')
    school = data.get('school')
    if school is not None:
        school = intake.identifier(school, 'school')
    return {'scope': found['scope'], 'street': street, 'number': number, 'day': when,
            'received': received, 'period': found['period'], 'school': school}


def request_fingerprint(number_of_ticket, shape):
    return payload_hash({'state': 'request', 'ticket': number_of_ticket, 'shape': shape})


def rejection_fingerprint(data):
    return payload_hash({'state': 'rejected', 'data': data})


def register(db, data):
    number_of_ticket = ticket(data.get('ticket') if isinstance(data, dict) else None)
    known = db.execute('SELECT fingerprint FROM verification_request WHERE ticket=?',
                       (number_of_ticket,)).fetchone()
    old_rejection = db.execute('SELECT fingerprint FROM verification_rejection WHERE ticket=?',
                               (number_of_ticket,)).fetchone()
    if known is not None:
        try:
            shape = validate(data)
        except ValueError as problem:
            raise ServiceError(409, 'ticket_conflict',
                               'This ticket already records another request') from problem
        if known['fingerprint'] != request_fingerprint(number_of_ticket, shape):
            raise ServiceError(409, 'ticket_conflict', 'This ticket already records another request')
        return read_ticket(db, {'ticket': number_of_ticket}, created=False)
    if old_rejection is not None:
        if old_rejection['fingerprint'] != rejection_fingerprint(data):
            raise ServiceError(409, 'ticket_conflict', 'This ticket already records another request')
        return read_ticket(db, {'ticket': number_of_ticket}, created=False)

    try:
        shape = validate(data)
    except ValueError as problem:
        found = directory(data)
        db.execute('''INSERT INTO verification_rejection(ticket,reason,fingerprint,scope,period)
            VALUES(?,?,?,?,?)''',
                   (number_of_ticket, str(problem), rejection_fingerprint(data),
                    found['scope'], found['period']))
        return read_ticket(db, {'ticket': number_of_ticket}, created=True)

    scope, street = shape['scope'], shape['street']
    house_number, when = shape['number'], shape['day']
    fingerprint = request_fingerprint(number_of_ticket, shape)
    school = shape['school'] if shape['school'] is not None else resolve_school(
        db, scope, street, house_number, when)
    key = household_key(scope, when, street, house_number)
    holder = db.execute('''SELECT ticket,period FROM verification_request
        WHERE household=? AND state='registered' ''', (key,)).fetchone()
    if holder is not None:
        db.execute('''INSERT INTO verification_request
            (ticket,scope,street,number,day,school,period,received,household,state,reason,
             duplicate_of,household_number,fingerprint) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                   (number_of_ticket, scope, street, house_number, when, school,
                    holder['period'], shape['received'], key, DUPLICATE,
                    DUPLICATE_REASON, holder['ticket'], None, fingerprint))
        return read_ticket(db, {'ticket': number_of_ticket}, created=True)
    household_number = db.execute('''SELECT COALESCE(MAX(household_number),0)+1
        FROM verification_request WHERE scope=? AND period=? ''',
                                  (scope, shape['period'])).fetchone()[0]
    db.execute('''INSERT INTO verification_request
        (ticket,scope,street,number,day,school,period,received,household,state,reason,
         duplicate_of,household_number,fingerprint) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
               (number_of_ticket, scope, street, house_number, when, school,
                shape['period'], shape['received'], key, REGISTERED, None, None,
                household_number, fingerprint))
    outcome = None
    if shape['received'] > shape['day'] and db.execute(
            'SELECT 1 FROM pending_bulletin WHERE scope=? AND period=?',
            (scope, shape['period'])).fetchone():
        # A late application is filed under its original period and added to
        # that period's latest issue as a supplement.  On-time applications
        # wait for the next period's issue.
        outcome = _supplement(db, scope, shape['period'])
    result = read_ticket(db, {'ticket': number_of_ticket}, created=True)
    if outcome is not None:
        result['supplement'] = {'published': outcome.get('published', False),
                                'reason': outcome.get('reason'),
                                'bulletin': outcome.get('bulletin'),
                                'revision': outcome.get('revision')}
    return result


def find_ticket(db, number_of_ticket):
    row = db.execute('SELECT * FROM verification_request WHERE ticket=?', (number_of_ticket,)).fetchone()
    if row is not None:
        return row
    rejected = db.execute('SELECT * FROM verification_rejection WHERE ticket=?', (number_of_ticket,)).fetchone()
    if rejected is not None:
        return rejected
    raise ServiceError(404, 'ticket_missing', 'Verification ticket was not found')


def read_ticket(db, data, created=None):
    number_of_ticket = ticket(data.get('ticket'))
    row = find_ticket(db, number_of_ticket)
    if 'household' not in row.keys():
        result = {'ticket': number_of_ticket, 'state': REJECTED, 'reason': row['reason'],
                  'scope': row['scope'], 'period': row['period'], 'counted': False}
    else:
        result = {
            'ticket': row['ticket'], 'scope': row['scope'], 'street': row['street'],
            'number': row['number'], 'day': row['day'], 'received': row['received'],
            'period': row['period'], 'school': row['school'], 'state': row['state'],
            'reason': row['reason'], 'duplicate_of': row['duplicate_of'],
            'late': row['received'] > row['day'], 'counted': row['state'] == REGISTERED,
            'household': f"{row['scope']}/{row['street']}/{row['day']}/{row['number']}",
            'household_number': row['household_number'],
            'bulletin': row['bulletin'], 'release': row['release'],
            'street_publication': _publication(db, row, 'street'),
            'school_publication': _publication(db, row, 'school'),
        }
    if created is not None:
        result['created'] = created
    return result


def _publication(db, row, dimension):
    """How the ticket's cell stands in the issue that released it.

    A withheld or suppressed cell reports its status only, so a ticket holder
    learns no more than any other reader of the same bulletin.
    """
    if row['state'] != REGISTERED:
        return {'status': 'duplicate_household'}
    if row['bulletin'] is None:
        return {'status': 'pending_issue'}
    name = row['street'] if dimension == 'street' else (row['school'] or UNASSIGNED)
    bulletin = db.execute('SELECT * FROM pending_bulletin WHERE id=?', (row['bulletin'],)).fetchone()
    status = bulletin['street_status'] if dimension == 'street' else bulletin['school_status']
    if status != PUBLISHED:
        return {'status': WITHHELD}
    cell = db.execute('''SELECT count,published FROM pending_bulletin_cell
        WHERE bulletin=? AND dimension=? AND name=?''',
                      (row['bulletin'], dimension, name)).fetchone()
    if cell is None or cell['published'] != EXACT:
        return {'status': SUPPRESSED}
    return {'status': PUBLISHED, 'count': cell['count']}


def _period_total(db, scope, original_period):
    """Registered households in one period; duplicates and rejections excluded."""
    return db.execute('''SELECT count(*) FROM verification_request
        WHERE scope=? AND period=? AND state='registered' ''',
                      (scope, original_period)).fetchone()[0]


def _counts(db, scope, original_period, unreleased):
    """Street and school cell counts for one issue (not a running total)."""
    condition = ' AND bulletin IS NULL' if unreleased else ''
    streets = {row['street']: row['count'] for row in db.execute(
        f'''SELECT street,count(*) AS count FROM verification_request
        WHERE scope=? AND period=? AND state='registered'{condition}
        GROUP BY street''', (scope, original_period)).fetchall()}
    schools = {(row['school'] if row['school'] is not None else UNASSIGNED): row['count']
               for row in db.execute(f'''SELECT school,count(*) AS count FROM verification_request
        WHERE scope=? AND period=? AND state='registered'{condition}
        GROUP BY school''', (scope, original_period)).fetchall()}
    return streets, schools


def compose(counts):
    """Decide one table: exact cells, suppressed cells, or the whole table withheld.

    Any cell of one or two households is suppressed.  A single suppressed cell
    could be recovered by subtracting the printed cells from the printed issue
    total, and suppressed cells that all hold one household are determined just
    by their number; in both cases the smallest printed cell joins the
    suppressed set.  If no printed cell is left, the table stays published only
    when the suppressed cells alone allow more than one composition.
    """
    ordered = dict(sorted(counts.items()))
    total = sum(ordered.values())
    hidden = {name for name, count in ordered.items() if count < SMALL}
    if not hidden or (len(hidden) >= 2 and sum(ordered[name] for name in hidden) > len(hidden)):
        return {'total': total, 'cells': ordered, 'hidden': tuple(sorted(hidden)),
                'status': PUBLISHED}
    while True:
        printed = [name for name in ordered if name not in hidden]
        hidden_total = sum(ordered[name] for name in hidden)
        if len(hidden) >= 2 and hidden_total > len(hidden):
            break
        if not printed:
            return {'total': total, 'cells': ordered, 'hidden': tuple(sorted(hidden)),
                    'status': WITHHELD}
        hidden.add(min(printed, key=lambda name: (ordered[name], name)))
    return {'total': total, 'cells': ordered, 'hidden': tuple(sorted(hidden)), 'status': PUBLISHED}


def _write_cells(db, bulletin_id, dimension, composition):
    for name, count in composition['cells'].items():
        state = SUPPRESSED if name in composition['hidden'] else EXACT
        db.execute('''INSERT INTO pending_bulletin_cell(bulletin,dimension,name,count,published)
            VALUES(?,?,?,?,?)''', (bulletin_id, dimension, name, count, state))


def _table(db, bulletin_id, dimension, status):
    if status != PUBLISHED:
        return {'status': WITHHELD, 'cells': None, 'suppressed': None}
    rows = db.execute('''SELECT name,count,published FROM pending_bulletin_cell
        WHERE bulletin=? AND dimension=? ORDER BY name''', (bulletin_id, dimension)).fetchall()
    cells = [{'name': row['name'],
              'count': row['count'] if row['published'] == EXACT else None,
              'status': row['published']} for row in rows]
    return {'status': PUBLISHED, 'cells': cells,
            'suppressed': sum(row['published'] == SUPPRESSED for row in rows)}


def _release(db, bulletin_id, depth=0):
    bulletin = db.execute('SELECT * FROM pending_bulletin WHERE id=?', (bulletin_id,)).fetchone()
    if bulletin is None:
        raise ServiceError(404, 'bulletin_missing', 'Household bulletin was not found')
    output = {
        'published': True, 'bulletin': bulletin['id'], 'scope': bulletin['scope'],
        'period': bulletin['period'], 'revision': bulletin['revision'], 'kind': bulletin['kind'],
        'total': bulletin['total'], 'district_total': bulletin['district_total'],
        'street_table': _table(db, bulletin['id'], 'street', bulletin['street_status']),
        'school_table': _table(db, bulletin['id'], 'school', bulletin['school_status']),
    }
    if bulletin['previous'] is not None:
        if depth >= REPRINT_DEPTH:
            output['reprinted_through'] = bulletin['previous']
        else:
            output['reprinted'] = _release(db, bulletin['previous'], depth + 1)
    else:
        output['reprinted'] = None
    return output


def _emit(db, scope, original_period, latest, streets, schools):
    street_result = compose(streets)
    school_result = compose(schools)
    added = sum(streets.values())
    base_total = 0 if latest is None else latest['district_total']
    revision = 0 if latest is None else latest['revision'] + 1
    bulletin_id = db.execute('''INSERT INTO pending_bulletin
        (scope,period,revision,kind,total,district_total,street_status,school_status,previous)
        VALUES(?,?,?,?,?,?,?,?,?)''',
                             (scope, original_period, revision,
                              'base' if latest is None else 'supplement', added,
                              base_total + added, street_result['status'], school_result['status'],
                              None if latest is None else latest['id'])).lastrowid
    if street_result['status'] == PUBLISHED:
        _write_cells(db, bulletin_id, 'street', street_result)
    if school_result['status'] == PUBLISHED:
        _write_cells(db, bulletin_id, 'school', school_result)
    if latest is None:
        db.execute('''UPDATE verification_request SET bulletin=?,release=0
            WHERE scope=? AND period=? AND state='registered' ''',
                   (bulletin_id, scope, original_period))
    else:
        db.execute('''UPDATE verification_request SET bulletin=?,release=?
            WHERE scope=? AND period=? AND state='registered' AND bulletin IS NULL''',
                   (bulletin_id, revision, scope, original_period))
    return _release(db, bulletin_id)


def publish(db, data):
    scope = intake.identifier(data.get('scope'), 'scope')
    original_period = period(data.get('period'))
    if db.execute('SELECT 1 FROM pending_bulletin WHERE scope=? AND period=?',
                  (scope, original_period)).fetchone():
        raise ServiceError(409, 'bulletin_exists', 'This period already has a published bulletin')
    streets, schools = _counts(db, scope, original_period, unreleased=False)
    return _emit(db, scope, original_period, None, streets, schools)


def _supplement(db, scope, original_period, expected=None):
    latest = db.execute('''SELECT * FROM pending_bulletin WHERE scope=? AND period=?
        ORDER BY revision DESC LIMIT 1''', (scope, original_period)).fetchone()
    if latest is None:
        raise ServiceError(404, 'bulletin_missing', 'Publish the period bulletin first')
    if expected is not None and expected != latest['revision']:
        raise ServiceError(409, 'bulletin_moved', 'Read the current bulletin revision before supplementing')
    streets, schools = _counts(db, scope, original_period, unreleased=True)
    if not streets:
        return {'published': False, 'reason': 'no_new_households', 'bulletin': latest['id'],
                'revision': latest['revision'], 'district_total': latest['district_total']}
    return _emit(db, scope, original_period, latest, streets, schools)


def supplement(db, data):
    scope = intake.identifier(data.get('scope'), 'scope')
    original_period = period(data.get('period'))
    expected = data.get('expected_revision')
    if expected is not None:
        expected = intake.integer(expected, 'expected_revision', 0)
    return _supplement(db, scope, original_period, expected)


def read_bulletin(db, data):
    if data.get('bulletin') is not None:
        return _release(db, intake.integer(data.get('bulletin'), 'bulletin', 1))
    scope = intake.identifier(data.get('scope'), 'scope')
    original_period = period(data.get('period'))
    rows = db.execute('''SELECT id,revision FROM pending_bulletin WHERE scope=? AND period=?
        ORDER BY revision''', (scope, original_period)).fetchall()
    if not rows:
        raise ServiceError(404, 'bulletin_missing', 'Household bulletin was not found')
    revision = data.get('revision')
    if revision is None:
        return _release(db, rows[-1]['id'])
    revision = intake.integer(revision, 'revision', 0)
    for row in rows:
        if row['revision'] == revision:
            return _release(db, row['id'])
    raise ServiceError(404, 'bulletin_missing', 'Household bulletin revision was not found')


def tickets(db, data):
    scope = intake.identifier(data.get('scope'), 'scope')
    original_period = period(data.get('period'))
    state = data.get('state')
    if state is not None and state not in (REGISTERED, DUPLICATE):
        raise ValueError('state must be registered or duplicate')
    after = intake.text(data.get('after'), 'after') if data.get('after') is not None else None
    limit = intake.integer(data.get('limit', 20), 'limit', 1, 100)
    rows = db.execute('''SELECT ticket FROM verification_request
        WHERE scope=? AND period=? AND (? IS NULL OR state=?) AND (? IS NULL OR ticket>?)
        ORDER BY ticket LIMIT ?''',
                      (scope, original_period, state, state, after, after, limit + 1)).fetchall()
    tickets = [read_ticket(db, {'ticket': row['ticket']}) for row in rows[:limit]]
    return {'scope': scope, 'period': original_period, 'tickets': tickets,
            'next_after': rows[limit - 1]['ticket'] if len(rows) > limit else None}
