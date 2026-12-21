"""Separate immutable, already graded papers from the invited profile's hot JSON."""
from collections import OrderedDict
import json
from threading import Lock
from uuid import uuid4


class GradedPapers:
    """Only committed, immutable pages may be reused between requests for one owner.

    Keep the ordered quiz keys in the original profile. Unsubmitted papers and the
    short tail of recent grades stay inline. The application still sees full papers
    in issue order, including their original versioned question and answer keys.
    """
    page_size = 64
    cache_limit = 16 * 1024 * 1024  # serialized bytes, not Python heap usage

    def __init__(self):
        self.cache = OrderedDict()
        self.size = 0
        self.lock = Lock()

    @staticmethod
    def create(db):
        db.execute("""CREATE TABLE IF NOT EXISTS graded_papers (
            account_id INTEGER NOT NULL REFERENCES pilot_accounts(id) ON DELETE CASCADE,
            page_id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (account_id, page_id)
        )""")

    def forget(self, owner=None):
        with self.lock:
            for key in list(self.cache):
                if owner is None or key[0] == owner:
                    self.size -= self.cache.pop(key)[1]

    def _read(self, db, owner, page, cache):
        key = (owner, page)
        if cache:
            with self.lock:
                if key in self.cache:
                    self.cache.move_to_end(key)
                    return self.cache[key][0]
        row = db.execute('SELECT body FROM graded_papers WHERE account_id=? AND page_id=?', key).fetchone()
        if row is None:
            raise RuntimeError('Graded paper page is missing')
        value = json.loads(row[0])
        if cache:
            # Only serialized client requests use the cache. Maintenance has
            # independent snapshots and never populates it.
            cost = len(row[0].encode())
            with self.lock:
                self.cache[key] = (value, cost)
                self.size += cost
                while self.size > self.cache_limit:
                    self.size -= self.cache.popitem(last=False)[1]
        return value

    def expand(self, db, owner, data, *, cache):
        pages, links = {}, {}
        for key, page in data['quizzes'].items():
            if isinstance(page, str):
                if page not in pages:
                    pages[page] = self._read(db, owner, page, cache)
                links[key] = page
                data['quizzes'][key] = pages[page][key]
        return links

    def compact(self, db, owner, data, links, serialize):
        # This runs inside the same write transaction as the grade and task
        # changes. New pages will only enter the cache on a later committed read.
        papers = data['quizzes']
        tail = [key for key, item in papers.items() if key not in links and 'result' in item]
        for start in range(0, len(tail) - self.page_size + 1, self.page_size):
            group = tail[start:start + self.page_size]
            page = uuid4().hex
            db.execute('INSERT INTO graded_papers(account_id,page_id,body) VALUES (?,?,?)',
                       (owner, page, serialize({key: papers[key] for key in group})))
            links.update(dict.fromkeys(group, page))
        if not links:
            return serialize(data)
        compact = {key: links.get(key, paper) for key, paper in papers.items()}
        return serialize({**data, 'quizzes': compact})
