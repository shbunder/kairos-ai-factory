"""Documents: design, decisions, research, how we work. Every version is kept."""

import re
import unicodedata

from kairos import projects
from kairos.errors import Refused, missing
from kairos.store import Row, Store, now
from kairos.tickets import note
from kairos.who import Who

_PATH = re.compile(r'[A-Za-z0-9][\w.-]*(/[A-Za-z0-9][\w.-]*)*')
# The documents that say how a project works, which the role texts call rules. A session Kairos started, the
# orchestrator too, is refused a change to them; a person changes them, and so does a session opened by hand.
RULES = ('how-we-work',)


def rule_form(path: str) -> str:
    """The first part of a path in one plain form: unicode normalised, case folded, spaces and underscores
    as dashes, a `.md` ending off. `How We Work.md/x` and `HOW-WE-WORK` both give `how-we-work`."""
    first = unicodedata.normalize('NFKC', path.split('/', 1)[0]).casefold().strip()
    first = re.sub(r'[\s_]+', '-', first)
    return first.removesuffix('.md')


def is_rule(path: str) -> bool:
    """True for a path that is a rule, or that begins with one, in any spelling."""
    form = rule_form(path)
    return any(form.startswith(rule) for rule in RULES)


def tree(store: Store, who: Who, project: str) -> list[Row]:
    who.may_use(project)
    projects.get(store, project)
    return store.all(
        'SELECT path, title, version, by, updated FROM docs WHERE project = ? ORDER BY path', project
    )


def get(store: Store, who: Who, project: str, path: str) -> Row:
    who.may_use(project)
    row = store.one('SELECT * FROM docs WHERE project = ? AND path = ?', project, path)
    if row is None:
        raise missing(f'The document {path}')
    return row


def history(store: Store, who: Who, project: str, path: str) -> list[Row]:
    """The versions, newest first, without their text: `version` gives one with it."""
    get(store, who, project, path)
    return store.all(
        'SELECT version, title, by, at FROM doc_versions WHERE project = ? AND path = ?'
        ' ORDER BY version DESC',
        project,
        path,
    )


def version(store: Store, who: Who, project: str, path: str, number: int) -> Row:
    get(store, who, project, path)
    row = store.one(
        'SELECT version, title, body, by, at FROM doc_versions'
        ' WHERE project = ? AND path = ? AND version = ?',
        project,
        path,
        number,
    )
    if row is None:
        raise missing(f'Version {number} of {path}')
    return row


def _title(body: str, path: str) -> str:
    heading = re.search(r'^#\s+(.+)$', body, re.MULTILINE)
    return heading[1].strip() if heading else path.rsplit('/', 1)[-1].replace('-', ' ')


def may_save(store: Store, who: Who, project: str, path: str) -> None:
    """Refuses a path under which `who` may save no document. The page asks it before a text is written."""
    who.may_change(project)
    if path.startswith('roles/'):
        who.only_owner('change what sessions are told')
    if is_rule(path) and who.session is not None:
        raise Refused(f'{path} says how the project works: only the owner and people change it.', 403)
    projects.get(store, project)
    if not _PATH.fullmatch(path) or '..' in path:
        raise Refused('A document path is like design/how-it-looks: letters, digits, dashes and slashes.')


def save(
    store: Store,
    who: Who,
    project: str,
    path: str,
    body: str,
    title: str = '',
    version: int | None = None,
    quiet: bool = False,
) -> Row:
    """`version`: the one the change was made on; 0 for a new document."""
    may_save(store, who, project, path)
    with store.change():
        before = store.one('SELECT * FROM docs WHERE project = ? AND path = ?', project, path)
        current = before['version'] if before else 0
        if version is not None and version != current:
            raise Refused(f'{path} changed while you were editing it. Read it again first.', 409)
        title = title or _title(body, path)
        if before and (before['body'], before['title']) == (body, title):
            return before
        # One that was removed goes on after its last version: those stay.
        last = store.one(
            'SELECT MAX(version) AS version FROM doc_versions WHERE project = ? AND path = ?', project, path
        )
        row = {
            'project': project,
            'path': path,
            'title': title,
            'body': body,
            'version': ((last or {})['version'] or 0) + 1,
            'by': who.name,
        }
        store.put('docs', ('project', 'path'), **row, updated=now())
        store.add('doc_versions', **row, at=now())
        store.index(project, 'doc', path, title, body)
        if not quiet:
            note(store, project, None, 'doc', f'{"Changed" if before else "New"} document: {title}', who)
    store.tell(project, 'docs')
    return get(store, who, project, path)


def remove(store: Store, who: Who, project: str, path: str) -> None:
    """Its versions stay, so it can be brought back."""
    who.only_owner('remove a document')
    get(store, who, project, path)
    with store.change():
        store.run('DELETE FROM docs WHERE project = ? AND path = ?', project, path)
        store.run("DELETE FROM search WHERE project = ? AND kind = 'doc' AND ref = ?", project, path)
        note(store, project, None, 'doc', f'Removed document: {path}', who)
    store.tell(project, 'docs')


def search(store: Store, who: Who, words: str, project: str = '') -> list[Row]:
    """`state`: where a ticket stands, empty for a document."""
    if project:
        who.may_use(project)
    terms = re.findall(r'\w+', words)
    if not terms:
        return []
    query = ' '.join(f'"{term}"*' for term in terms)
    rows = store.all(
        "SELECT search.project, kind, ref, search.title, COALESCE(t.state, '') AS state,"
        " snippet(search, 4, '', '', '…', 18) AS part FROM search"
        " LEFT JOIN tickets t ON kind = 'ticket' AND t.project = search.project AND t.key = ref"
        ' WHERE search MATCH ? ORDER BY rank',  # every hit: a cut would lose one project's (KAI-57)
        query,
    )
    return [r for r in rows if (not project or r['project'] == project) and who.sees(r['project'])][:30]
